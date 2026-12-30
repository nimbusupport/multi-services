"""Keep execution receipts separate from replaceable Forms snapshots."""

from collections import Counter
from hashlib import sha256
from uuid import UUID

from services import nimbus_forms as forms, nimbus_order_inbox as inbox
from services.nimbus_recording_sync import order_key


STATUS = "nimbus_360_feature_status"
DRAFTS = "nimbus_360_sms_drafts"
SERVICES = {
    "recording": forms.RECORDING_OPENING_SKUS,
    "bot": {"HOT-000055", "HOT-000515", "HOT-000549"},
    "human": {"HOT-000054"},
    "f2m": {"HOT-000048"},
    "storage": {"HOT-000051", "HOT-000052", "HOT-000053"},
    "call_recording": {"HOT-000050"},
}
SMS_SELECT = ",".join([
    "id", "order_id", "order_number", "customer_domain", f"receipts:{STATUS}(*)",
    "features:card->features", "discrete_phone_numbers:card->discrete_phone_numbers",
    *[f"{key}:card->>{key}" for key in (
        "business_name", "business_id", "domain_number", "project_number", "phone_range_start", "phone_range",
    )],
])


def feature_items(features):
    # Prefer Forms item IDs for repeated SKUs, retaining stable keys for legacy singletons.
    totals = Counter(forms.sku_key(item) for item in features or [])
    counts = Counter()
    for item in features or []:
        sku = forms.sku_key(item)
        counts[sku] += 1
        token = item.get("order_item_id") if totals[sku] > 1 else None
        yield f"{sku}:{token or counts[sku]}", item


def messages(key, item):
    for index, text in enumerate(item.get("sms_texts") or []):
        if isinstance(text, str) and text.strip():
            yield f"{key}:{index}", text.strip()


def with_status(card, receipts):
    pending = {r["feature_key"] for r in receipts if r.get("forms_pending")}
    done = {r["feature_key"] for r in receipts if not r.get("forms_pending")}
    saved = {r["feature_key"]: r["sms_text"] for r in receipts if r.get("sms_text") and not r.get("forms_pending")}
    features = []
    for key, item in feature_items(card.get("features")):
        keys = [k for k, _ in messages(key, item)] if item.get("is_sms") else [key]
        if item.get("is_sms") and keys:
            item = {**item, "sms_texts": [saved.get(k, text) for k, text in messages(key, item)]}
        completed = (bool(item.get("sms_completed")) and pending.isdisjoint(keys)) or (
            bool(keys) and done.issuperset(keys)
        )
        if export_sku := forms.recording_export_sku(item):
            item = {**item, "recording_export_sku": export_sku}
        features.append({**item, "feature_key": key, "completed": completed})
    return {**card, "features": features}


def service_items(request, number, service, *, project=None):
    key = order_key(number)
    if not key:
        return []
    variants = sorted({key, key.zfill(5), str(number).strip().split("-")[-1]})
    rows = request("GET", inbox.TABLE, params={
        "order_suffix": f"in.({','.join(variants)})",
        "select": f"order_id,order_number,project:card->>project_number,features:card->features,receipts:{STATUS}(feature_key)",
    }).json()
    if len(rows) != 1:
        return []
    row = rows[0]
    if project and row.get("project") and str(row["project"]).strip() != project:
        return []
    if str(number).upper().startswith("ORD-") and row.get("order_number") != str(number).upper():
        return []
    done = {receipt["feature_key"] for receipt in row.get("receipts") or []}
    return [
        {"order_id": row["order_id"], "feature_key": item_key, "name": item.get("name") or item.get("sku")}
        for item_key, item in feature_items(row["features"])
        if forms.sku_key(item) in SERVICES[service] and item_key not in done
    ]


def mark_service(request, items):
    receipts = [{"order_id": item["order_id"], "feature_key": item["feature_key"]} for item in items]
    if receipts:
        request("POST", STATUS, json_body=receipts, prefer="resolution=ignore-duplicates")


def sms_entries(row, *, include_unallocated=False):
    project = str(row.get("project_number") or "").strip()
    if not project or not project.strip("0"):
        return
    domain = row.get("customer_domain")
    if domain is None:
        domain = row.get("domain_number")
    discrete = row.get("discrete_phone_numbers") or []
    start = row.get("phone_range_start")
    if not start and " – " in (row.get("phone_range") or ""):
        # Snapshots saved before phone_range_start was stored separately.
        start = row["phone_range"].split(" – ", 1)[0]
    did = next((str(d).strip() for d in discrete if d and str(d).strip()), str(start or "").strip())
    if str(domain).strip().lower() in ("missing", "accepted"):
        domain = ""
    receipts = {r["feature_key"]: r for r in row.get("receipts") or []}
    for key, item in feature_items(row["features"]):
        if forms.sku_key(item) not in forms.SMS_SKUS:
            continue
        for feature_key, text in messages(key, item):
            receipt = receipts.get(feature_key)
            if not receipt and item.get("sms_completed"):
                continue
            if receipt and (receipt["cgr_saved"] or not include_unallocated):
                continue
            yield {
                "source": "nimbus", "order_id": row["order_id"], "order_number": row["order_number"],
                "sms_item_id": item.get("order_item_id"),
                "feature_key": feature_key, "name": row.get("business_name") or "",
                "idnumber": str(row.get("business_id") or ""), "text": text,
                "domain": receipt["domain"] if receipt else str(domain or "").strip(),
                "did": receipt["did"] if receipt else did,
                "status": "ממתין", "confirmed": bool(receipt),
                "numbercgr": receipt["numbercgr"] if receipt else "",
            }


def draft_key(customer):
    # The sheet stores just the suffix, sometimes without leading zeroes.
    number = order_key(customer.get("order_number"))
    if number:
        return f"order:{number}"
    identity = "\n".join(str(customer.get(k) or "") for k in ("sheet_row", "idnumber", "name"))
    return "sheet:" + sha256(identity.encode("utf-8")).hexdigest()


def list_drafts(request):
    drafts = []
    while True:
        rows = request("GET", DRAFTS, params={
            "select": "draft_key,order_number,customer_name", "order": "created_at.desc,draft_key",
            "limit": 500, "offset": len(drafts),
        }).json()
        drafts.extend(rows)
        if len(rows) < 500:
            return drafts


def active_customers(customers, drafts):
    hidden = {row["draft_key"] for row in drafts}
    active = []
    for customer in customers:
        key = draft_key(customer)
        if key not in hidden:
            active.append({**customer, "draft_key": key})
    return active


def pending_sms(request, sheet_orders, *, unallocated=None):
    after = 0
    while True:
        rows = request("GET", inbox.TABLE, params={
            "select": SMS_SELECT, "card->>project_number": "not.is.null",
            "order": "id.asc", "id": f"gt.{after}", "limit": 500,
        }).json()
        for row in rows:
            if order_key(row["order_number"]) not in sheet_orders:
                for entry in sms_entries(row, include_unallocated=unallocated is not None):
                    if entry["confirmed"]:
                        unallocated.append(entry)
                    else:
                        yield entry
        if len(rows) < 500:
            return
        after = rows[-1]["id"]


def verify_sms(request, customer):
    order_id = str(UUID(str(customer.get("order_id"))))
    rows = request("GET", inbox.TABLE, params={"order_id": f"eq.{order_id}", "select": SMS_SELECT}).json()
    original = customer.get("original_text", customer.get("text"))
    for entry in sms_entries(rows[0], include_unallocated=True) if rows else []:
        if (entry["feature_key"] == customer.get("feature_key")
                and isinstance(original, str) and entry["text"] == original.strip()):
            return entry
    raise ValueError("SMS order changed or already completed")


def mark_external_sms(request, customers, hidden):
    """Record status only. Never turn a suggested number into an allocation."""
    ids = list(dict.fromkeys(str(UUID(str(c.get("order_id")))) for c in customers))
    pending = {}
    for offset in range(0, len(ids), 40):
        rows = request("GET", inbox.TABLE, params={
            "order_id": f"in.({','.join(ids[offset:offset + 40])})", "select": SMS_SELECT,
        }).json()
        for row in rows:
            for entry in sms_entries(row):
                if draft_key(entry) not in hidden:
                    pending[entry["order_id"], entry["feature_key"]] = entry
    selected = []
    for customer in customers:
        key = customer["order_id"], customer.get("feature_key")
        entry = pending.pop(key, None)
        if (not entry or entry["sms_item_id"] != customer.get("sms_item_id")
                or entry["text"] != customer.get("original_text")):
            raise ValueError("Stale or invalid SMS selection")
        selected.append({
            "order_id": entry["order_id"], "feature_key": entry["feature_key"],
            "domain": entry["domain"] or str(customer.get("domain") or "").strip() or None,
            "sms_item_id": entry["sms_item_id"],
        })
    request("POST", STATUS, json_body=selected, prefer="resolution=ignore-duplicates")


def confirm_sms(request, entry, domain, did, number, text):
    receipt = {
        "order_id": entry["order_id"], "feature_key": entry["feature_key"],
        "numbercgr": number, "domain": domain, "did": did, "cgr_saved": False,
        "sms_item_id": entry["sms_item_id"], "sms_text": text, "forms_pending": False,
    }
    request("POST", STATUS, json_body=receipt)
    return receipt


def sms_receipt(request, customer):
    rows = request("GET", STATUS, params={
        "order_id": f"eq.{UUID(str(customer.get('order_id')))}",
        "feature_key": f"eq.{customer.get('feature_key')}",
    }).json()
    if not rows or not rows[0].get("numbercgr"):
        raise ValueError("Missing VOIPAPPZ confirmation")
    return rows[0]


def finish_sms(request, receipt):
    request("PATCH", STATUS, params={
        "order_id": f"eq.{receipt['order_id']}", "feature_key": f"eq.{receipt['feature_key']}",
    }, json_body={"cgr_saved": True})

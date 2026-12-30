"""Join Nimbus service items and execution receipts with the legacy worksheets."""
from collections import defaultdict
from datetime import datetime
import re

from services import nimbus_features as features, nimbus_forms as forms, nimbus_order_inbox as inbox
from services.cancellation_report import clean_agent
from services.nimbus_recording_sync import ISRAEL, order_key


SERVICE_KEYS = {
    "recording": "recording_opening", "bot": "bot", "human": "human_service",
    "storage": "recording_storage", "f2m": "f2m",
    "call_recording": "call_recording",
}
SKU_SERVICE = {sku: SERVICE_KEYS[name] for name, skus in features.SERVICES.items() for sku in skus}
SKU_SERVICE.update(dict.fromkeys(forms.SMS_SKUS, "sms"))
NIMBUS_ONLY = {"HOT-000488": "background_music"}
SKU_SERVICE.update(NIMBUS_ONLY)
CARD_SELECT = ",".join((
    "id", "order_id", "order_number", "business_id:card->>business_id",
    "business_name:card->>business_name", "created_at:card->>created_at",
    "agent_name:card->sales_agent->>name", "agent_email:card->sales_agent->>email",
    "project_number:card->>project_number", "site_number:card->>site_number", "project_manager:card->project_manager->>name", "features:card->features",
))


def local_date(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return (stamp.astimezone(ISRAEL) if stamp.tzinfo else stamp).date()
    except ValueError:
        return None


def number_key(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if digits.startswith("972"):
        digits = digits[3:]
    return digits.lstrip("0")


def receipts(request, *, sms_only=False):
    offset = 0
    while True:
        params = {
            "select": "order_id,feature_key,confirmed_at,numbercgr,domain,forms_pending",
            "order": "order_id,feature_key", "limit": 500, "offset": offset,
        }
        if sms_only:
            params["or"] = "(" + ",".join(f"feature_key.like.{sku}:*" for sku in sorted(forms.SMS_SKUS)) + ")"
        rows = request("GET", features.STATUS, params=params).json()
        yield from rows
        if len(rows) < 500:
            return
        offset += len(rows)


def sms_completions(receipts, allocations):
    """Keep real allocations distinct. Manual Done can fill a missing domain only once."""
    result = {}
    manual = []
    for receipt in receipts:
        if receipt["feature_key"].split(":")[0] not in forms.SMS_SKUS:
            continue
        number = number_key(receipt.get("numbercgr"))
        date = local_date(receipt.get("confirmed_at"))
        if not number:
            if date and not receipt.get("forms_pending"):
                manual.append(dict(receipt, date=date))
            continue
        if receipt.get("forms_pending") or not date:
            result.setdefault(number, None)
        elif not result.get(number) or date < result[number]["date"]:
            result[number] = dict(receipt, date=date)
    for index, number, domain, date in allocations:
        key = number_key(number)
        if key and date:
            result.setdefault(key, dict(row=index, domain=domain, business_name=domain or number, date=date))
    completed = [item for item in result.values() if item]
    by_domain = {}
    for item in sorted(completed, key=lambda x: x["date"]):
        domain = str(item.get("domain") or "").strip().casefold()
        if domain:
            by_domain[domain] = item
    for item in sorted(manual, key=lambda x: x["confirmed_at"]):
        domain = str(item.get("domain") or "").strip().casefold()
        key = domain or (item["order_id"], item["feature_key"])
        existing = by_domain.get(key)
        if existing is None:
            completed.append(item)
            by_domain[key] = item
        elif not existing.get("order_id"):
            # Give an anonymous worksheet allocation its order identity, retaining its actual date.
            existing.update(order_id=item["order_id"], feature_key=item["feature_key"])
    return completed


def orders(request, *, select=CARD_SELECT):
    cursor = "0"
    while cursor is not None:
        rows, cursor = inbox.page(request, cursor, limit=500, select=select)
        yield from rows


def status_rows(cards, receipts, completions):
    by_service = defaultdict(list)
    by_order = defaultdict(dict)
    for receipt in receipts:
        by_order[receipt["order_id"]][receipt["feature_key"]] = receipt
    sms = defaultdict(list)
    for completion in completions:
        if completion.get("order_id"):
            sms[completion["order_id"]].append(completion)
    for card in cards:
        order_id = card["order_id"]
        recorded = by_order[order_id]
        base = dict(row=None, business_name=card.get("business_name") or "",
                    customer_id=card.get("business_id") or "", order_id=card["order_number"],
                    project_number=card.get("project_number") or "",
                    sales_agent=clean_agent(card.get("agent_name")) or clean_agent(card.get("agent_email")),
                    site_number=str(card.get("site_number") or "").strip(),
                    project_manager=card.get("project_manager") or "", sheet="Nimbus 360",
                    date=local_date(card.get("created_at")))
        for completion in sms[order_id]:
            by_service["sms"].append(dict(base, status="בוצע", date=completion["date"], sms_receipt=True))
        for key, item in features.feature_items(card.get("features")):
            service = SKU_SERVICE.get(forms.sku_key(item))
            if not service:
                continue
            if service == "sms":
                keys = [k for k, _ in features.messages(key, item)] or [key + ":0"]
                for message_key in keys:
                    receipt = recorded.get(message_key)
                    if receipt and not receipt.get("forms_pending"):
                        if not receipt.get("numbercgr") and not any(
                            c["feature_key"] == message_key for c in sms[order_id]
                        ):
                            # Keep additional orders searchable without adding monthly executions.
                            by_service[service].append(dict(base, status="בוצע", date=local_date(receipt["confirmed_at"])))
                        continue
                    done = item.get("sms_completed") and not receipt
                    by_service[service].append(dict(base, status="בוצע" if done else "ממתין",
                                                    forms_pending=bool(receipt)))
            else:
                receipt = recorded.get(key)
                date = local_date(receipt.get("confirmed_at")) if receipt else None
                by_service[service].append(dict(base, status="בוצע" if receipt else "ממתין",
                                                date=date or base["date"]))
    return by_service


def merge_rows(sheet_rows, nimbus_rows):
    """Match one sheet row per feature, without combining different customers or years."""
    candidates = defaultdict(list)
    for index, row in enumerate(nimbus_rows):
        key = order_key(row["order_id"])
        if key:
            candidates[key].append(index)
    matched = set()
    for row in sheet_rows:
        number = row["order_id"]
        choices = candidates.get(order_key(number), [])
        if forms.ORDER_NUMBER.fullmatch(number.upper()):
            choices = [i for i in choices if nimbus_rows[i]["order_id"] == number.upper()]
        customer = re.sub(r"\D", "", str(row["customer_id"])).lstrip("0")
        choices = [i for i in choices if i not in matched and
                   (not customer or not nimbus_rows[i]["customer_id"]
                    or re.sub(r"\D", "", str(nimbus_rows[i]["customer_id"])).lstrip("0") == customer)]
        if len({nimbus_rows[i]["order_id"] for i in choices}) != 1:
            yield row
            continue
        index = choices[0]
        matched.add(index)
        current = nimbus_rows[index]
        merged = {**row, **{k: v for k, v in current.items() if v}}
        for field in ("project_number", "site_number", "sales_agent"):
            if row.get(field):
                merged[field] = row[field]
        if not current.get("forms_pending") and current["status"] != "בוצע" and row["status"] != "לא הוגדר":
            merged.update(status=row["status"], date=row["date"] or current["date"])
        merged["sheet"] = row["sheet"] + " / Nimbus 360"
        yield merged
    for index, row in enumerate(nimbus_rows):
        if index not in matched:
            yield row

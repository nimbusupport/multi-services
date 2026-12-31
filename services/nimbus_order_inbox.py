import os
import re
from uuid import UUID

from services import nimbus_forms


TABLE = "nimbus_360_order_snapshots"
MAX_BATCH_SIZE = 50
INITIAL_PAGE_SIZE = 50
CONTINUATION_PAGE_SIZE = 100
SUMMARY_FIELDS = (
    "order_number", "business_name", "business_id", "address", "domain_number", "created_at",
    "scheduled_date", "signature_completed_at", "status", "technician_name", "phone",
)
SUMMARY_SELECT = ",".join(("id", "order_id", "customer_domain", *(f"{key}:card->{key}" for key in SUMMARY_FIELDS)))


def enabled():
    return os.getenv("VERCEL") == "1" or os.getenv("NIMBUS_360_ORDER_SOURCE", "").strip().lower() != "pull"


def prepare_batch(body):
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object")
    records = body.get("records", [body])
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_BATCH_SIZE:
        raise ValueError("Expected 1 to 50 order snapshots")

    snapshots = {}
    for record in records:
        if not isinstance(record, dict) or record.get("event", "snapshot") != "snapshot":
            raise ValueError("Expected an order snapshot")
        revision = record.get("revision")
        if type(revision) is not int or not 0 <= revision <= 2**63 - 1:
            raise ValueError("An integer revision is required")
        try:
            card = nimbus_forms.customer_card_from_record(record)
            order = record["payload"].get("order") or {}
            order_id = str(UUID(record.get("order_id") or order.get("order_id") or ""))
            if order.get("order_id") and str(UUID(order["order_id"])) != order_id:
                raise ValueError("Order IDs must match")
        except (AttributeError, TypeError, ValueError, nimbus_forms.FormsResponseError) as exc:
            raise ValueError("Invalid order snapshot") from exc

        previous = snapshots.get(order_id)
        if previous is None or revision > previous["revision"]:
            snapshots[order_id] = {
                "order_id": order_id,
                "order_number": card["order_number"],
                "revision": revision,
                "card": card,
            }
    return list(snapshots.values())


def save(request, snapshots):
    return request(
        "POST", "rpc/nimbus_360_store_order_snapshots", json_body={"snapshots": snapshots},
    ).json()


def with_customer_domain(card, row):
    if row.get("customer_domain") is None:
        return card
    return {**card, "domain_number": row["customer_domain"]}


def summary(row, card):
    fields = with_customer_domain({key: card.get(key) for key in SUMMARY_FIELDS}, row)
    return {**fields, "order_id": row["order_id"]}


def page(request, after="0", *, limit, select="id,order_id,card", technician=None):
    rows = request("GET", TABLE, params={
        "select": select,
        "id": f"gt.{after}",
        "order": "id.asc",
        "limit": limit + 1,
        **({"card->>technician_name": f"eq.{technician}"} if technician else {}),
    }).json()
    return rows[:limit], str(rows[limit - 1]["id"]) if len(rows) > limit else None


def customer_page(request, after, *, technician=None):
    limit = INITIAL_PAGE_SIZE if int(after) == 0 else CONTINUATION_PAGE_SIZE
    rows, cursor = page(request, after, limit=limit, select=SUMMARY_SELECT, technician=technician)
    customers = [summary(row, row) for row in rows]
    return customers, cursor


def find(request, query, *, single=False):
    field = "order_number" if nimbus_forms.ORDER_NUMBER.fullmatch(query) else "order_suffix"
    rows = request("GET", TABLE, params={
        "select": ("order_id,card,customer_domain,receipts:nimbus_360_feature_status(feature_key,forms_pending,sms_text)"
                   if single else "order_id,card,customer_domain"),
        field: f"eq.{query}",
        "order": "id.desc",
        **({"limit": 1} if single else {}),
    }).json()
    if single:
        if not rows:
            return None
        from services.nimbus_features import with_status
        card = with_status(with_customer_domain(rows[0]["card"], rows[0]), rows[0].get("receipts") or [])
        return {**card, "order_id": rows[0]["order_id"]}
    return [summary(row, row["card"]) for row in rows]


def domains_by_suffix(request, suffixes):
    if not suffixes:
        return {}
    rows = request("GET", TABLE, params={
        "select": "order_suffix,customer_domain,domain_number:card->>domain_number",
        "order_suffix": f"in.({','.join(suffixes)})",
    }).json()
    domains = {}
    for row in rows:
        suffix = row["order_suffix"]
        # A suffix has no year. Don't guess between different orders.
        if suffix in domains:
            domains[suffix] = ""
            continue
        value = row.get("customer_domain")
        if value is None:
            value = row.get("domain_number")
        domain = str(value or "").strip()
        domains[suffix] = "" if domain.lower() in {"accepted", "missing"} else domain
    return domains


def business_changes(fields):
    allowed = {"phone_range", "discrete_phone_numbers", "phone", "contact_name"}
    if not isinstance(fields, dict) or not fields or not fields.keys() <= allowed:
        raise ValueError("יש לבחור שדה לעריכה")
    changes = {}
    for key, value in fields.items():
        if not isinstance(value, str) or len(value) > 3000:
            raise ValueError("ערך לא תקין")
        text = value.strip()
        if key == "contact_name":
            if len(text) > 150 or not text.isprintable():
                raise ValueError("שם הלקוח אינו תקין")
            changes[key] = text
        elif key == "phone":
            if text and (len(text) > 32 or not nimbus_forms.whatsapp_number(text)):
                raise ValueError("מספר הטלפון הנייד אינו תקין")
            changes[key] = text
        elif key == "discrete_phone_numbers":
            numbers = [v.strip() for v in re.split(r"[,;\n]", text) if v.strip()]
            if len(numbers) > 100 or any(not re.fullmatch(r"\+?[0-9]{3,15}", v) for v in numbers):
                raise ValueError("יש להזין מספרים בדידים מופרדים בפסיקים")
            changes[key] = list(dict.fromkeys(numbers))
        else:
            numbers = re.split(r"\s*[-–—]\s*", text) if text else []
            if len(numbers) > 2 or any(not re.fullmatch(r"\+?[0-9]{3,15}", v) for v in numbers):
                raise ValueError("יש להזין מספר מוביל או טווח של שני מספרים")
            if len(numbers) == 2 and (len(numbers[0]) != len(numbers[1]) or int(numbers[0]) > int(numbers[1])):
                raise ValueError("טווח המספרים אינו תקין")
            changes[key] = " – ".join(numbers)
            changes["phone_range_start"] = numbers[0] if numbers else None
    return changes


def update_customer_domain(request, order_number, domain, *, order_id=None):
    filters = {"order_number": f"eq.{order_number}"}
    if order_id is None:
        rows = request("GET", TABLE, params={**filters, "select": "id", "order": "id.desc", "limit": 1}).json()
        if not rows:
            return None
        filters["id"] = f"eq.{rows[0]['id']}"
    else:
        filters["order_id"] = f"eq.{order_id}"
    rows = request(
        "PATCH", TABLE,
        params={**filters, "select": "customer_domain"},
        json_body={"customer_domain": domain}, prefer="return=representation",
    ).json()
    return rows[0]["customer_domain"] if rows else None

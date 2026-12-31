import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests

from services.nimbus_product_catalog import PRODUCT_CATALOG


PAGE_SIZE = 10
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
ORDER_NUMBER = re.compile(r"ORD-[0-9]{4}-[0-9]{1,12}")
ORDER_SUFFIX = re.compile(r"[0-9]{1,12}")
CHANGE_CURSOR = re.compile(r"[0-9]{1,20}")
FIRST_ORDER_YEAR = 2026
SKU_FEATURES = {
    "HOT-000007": "רישיון שלוחה Centrex",
    "HOT-000048": "מייל2פקס",
    "HOT-000049": "SMS",
    "HOT-000050": "הקלטת שיחות",
    "HOT-000051": "אחסון הקלטות",
    "HOT-000052": "אחסון הקלטות",
    "HOT-000053": "אחסון הקלטות",
    "HOT-000054": "מוקד שירות אנושי חיצוני",
    "HOT-000055": "בוט קולי",
    "HOT-000484": "הקלטת פתיח ללא מוזיקת רקע",
    "HOT-000485": "הקלטת פתיח עם מוזיקת רקע",
    "HOT-000486": "הקלטת פתיח ללא מוזיקת רקע",
    "HOT-000487": "הקלטת פתיח עם מוזיקת רקע",
    "HOT-000488": "מוזיקה בהמתנה",
    "HOT-000513": "SMS",
    "HOT-000515": "בוט קולי",
    "HOT-000549": "בוט קולי",
    "HOT-000568": "הקלטת פתיח ללא מוזיקת רקע",
}
SMS_SKUS = {"HOT-000049", "HOT-000513"}
RECORDING_OPENING_SKUS = {"HOT-000484", "HOT-000485", "HOT-000486", "HOT-000487", "HOT-000568"}
INACTIVE_ASSIGNMENT_STATUSES = {"cancelled", "canceled", "rescheduled"}


class FormsConfigurationError(Exception):
    pass


class FormsResponseError(Exception):
    pass


class FormsRateLimitError(FormsResponseError):
    def __init__(self, retry_after):
        super().__init__("HTTP 429")
        self.retry_after = retry_after


def fetch_orders(params, *, changes=False):
    base_url = os.getenv("FORMSURL", "").strip().rstrip("/")
    token = os.getenv("FORMSTOKEN", "").strip()
    parsed_url = urlsplit(base_url)
    if parsed_url.scheme != "https" or not parsed_url.hostname or not token:
        raise FormsConfigurationError

    endpoint = f"{base_url}/apps/integrations/nimbus/v1/central-orders"
    if changes:
        endpoint += "/changes"
    with requests.get(
        endpoint,
        params=params,
        headers={"Accept": "application/json", "Authorization": f"Bearer {token}"},
        timeout=(3, 8),
        allow_redirects=False,
        stream=True,
    ) as response:
        if response.status_code == 429:
            raise FormsRateLimitError(response.headers.get("Retry-After") or "60")
        if response.status_code == 404 and "order_number" in params:
            # An exact lookup may return an empty result or an order-specific 404.
            if response.headers.get("Content-Type", "").startswith("application/json"):
                payload = read_json(response)
                if isinstance(payload, dict) and payload.get("code") in {"ORDER_NOT_FOUND", "NOT_FOUND"}:
                    return {"records": []}
        if response.status_code != 200:
            raise FormsResponseError(f"HTTP {response.status_code}")
        return read_json(response)


def read_json(response):
    body = bytearray()
    for chunk in response.iter_content(16384):
        body.extend(chunk)
        if len(body) > MAX_RESPONSE_BYTES:
            raise FormsResponseError("Response exceeds the size limit")
    try:
        return json.loads(body)
    except (ValueError, UnicodeError) as exc:
        raise FormsResponseError("Invalid JSON response") from exc


def order_records(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        raise FormsResponseError("Missing order records in response")
    return payload["records"]


def order_rows(payload):
    return [normalize_order(record) for record in order_records(payload)]


def date_sort_key(value):
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return date.replace(tzinfo=date.tzinfo or timezone.utc).timestamp()
    except (AttributeError, ValueError, OverflowError, OSError):
        return float("-inf")


def normalize_order(record, *, prefer_order_status=False):
    if not isinstance(record, dict) or not isinstance(record.get("payload"), dict):
        raise FormsResponseError("Invalid order in response")

    payload = record["payload"]
    order = payload.get("order") or {}
    customer = payload.get("customer") or {}
    branch = payload.get("branch") or {}
    telephony = payload.get("telephony") or {}
    order_number = order.get("order_number") or record.get("order_number")
    if not isinstance(order_number, str) or not ORDER_NUMBER.fullmatch(order_number):
        raise FormsResponseError("Invalid order number in response")

    confirmed_id = payload.get("confirmed_assignment_id") if record.get("confirmed_assignment_current") else None
    installations = payload.get("installations") or []
    installation = next(
        (site for site in installations if confirmed_id and any(
            assignee.get("assignment_id") == confirmed_id for assignee in site.get("assignments") or []
        )),
        None,
    )
    if installation is None:
        branch_id = order.get("branch_id")
        installation = max(
            installations,
            key=lambda site: (
                bool(branch_id and site.get("branch_id") == branch_id),
                date_sort_key(site.get("completed_at") or site.get("scheduled_date")),
            ),
            default={},
        )

    assignment = max(
        (item for item in installation.get("assignments") or []
         if item.get("status") not in INACTIVE_ASSIGNMENT_STATUSES),
        key=lambda item: (
            bool(confirmed_id and item.get("assignment_id") == confirmed_id),
            date_sort_key(item.get("assigned_at")),
        ),
        default={},
    )

    technician_assignment = assignment
    if not assignment.get("technician_name"):
        # Forms retains technician names on cancelled and rescheduled assignments.
        _, technician_assignment = max(
            ((site, item) for site in installations for item in site.get("assignments") or []),
            key=lambda pair: (
                bool(pair[1].get("technician_name")),
                pair[1].get("status") not in INACTIVE_ASSIGNMENT_STATUSES,
                pair[0] is installation,
                bool(confirmed_id and pair[1].get("assignment_id") == confirmed_id),
                date_sort_key(pair[1].get("assigned_at")),
            ),
            default=({}, assignment),
        )

    status = order.get("status") if prefer_order_status else installation.get("status")
    if order.get("signature_status") == "completed":
        status = "signature_completed"
    lifecycle = payload.get("lifecycle") or {}
    lifecycle_order = lifecycle.get("order") or {}
    fallback_status = status or installation.get("status") or order.get("status") or assignment.get("status")

    return {
        "order_number": order_number,
        "business_name": customer.get("business_name"),
        "business_id": customer.get("business_id"),
        "address": installation.get("formatted_address") or installation.get("address") or branch.get("address") or customer.get("business_address"),
        "domain_number": telephony.get("domain_number"),
        "created_at": order.get("created_at"),
        "scheduled_date": installation.get("scheduled_date") or assignment.get("scheduled_date"),
        "installation_completed_at": (lifecycle.get("installation") or {}).get("completed_at"),
        "signature_completed_at": order.get("signature_completed_at"),
        "assigned_at": technician_assignment.get("assigned_at"),
        "status": lifecycle_order.get("status", fallback_status),
        "technician_name": technician_assignment.get("technician_name"),
        "phone": customer.get("contact_phone") or installation.get("contact_phone") or branch.get("contact_phone") or customer.get("business_phone") or branch.get("phone"),
    }


def load_change_page(after, *, allow_removed=False):
    payload = fetch_orders({"after": after, "limit": PAGE_SIZE}, changes=True)
    if not isinstance(payload, dict):
        raise FormsResponseError("Invalid change page")
    records = payload.get("records")
    has_more = payload.get("has_more")
    if not isinstance(records, list) or len(records) > PAGE_SIZE or not isinstance(has_more, bool):
        raise FormsResponseError("Invalid change page")

    next_after = payload.get("next_after")
    if next_after is None and not has_more:
        next_after = after
    if (
        not isinstance(next_after, str)
        or not CHANGE_CURSOR.fullmatch(next_after)
        or int(next_after) < int(after)
        or (has_more and int(next_after) == int(after))
    ):
        raise FormsResponseError("Invalid change cursor")

    for record in records:
        if (allow_removed and isinstance(record, dict) and record.get("event") == "removed"
                and isinstance(record.get("order_id"), str) and record["order_id"]):
            continue
        if not isinstance(record, dict) or record.get("event") != "snapshot" or not isinstance(record.get("payload"), dict):
            raise FormsResponseError("Unrecognized order change event")
        order_id = record.get("order_id")
        if not isinstance(order_id, str) or not order_id:
            raise FormsResponseError("Missing order ID in change event")
    return records, next_after, has_more


def load_customer_page(after="0"):
    records, next_after, has_more = load_change_page(after)
    customers = [{**normalize_order(record), "order_id": record["order_id"]} for record in records]
    return customers, next_after if has_more else None


def find_customers(query):
    order_numbers = [query]
    if ORDER_SUFFIX.fullmatch(query):
        next_year = max(FIRST_ORDER_YEAR, datetime.now(timezone.utc).year) + 1
        order_numbers = [f"ORD-{year}-{query}" for year in range(next_year, FIRST_ORDER_YEAR - 1, -1)]

    customers = []
    for order_number in order_numbers:
        rows = order_rows(fetch_orders({"order_number": order_number}))
        customers.extend(row for row in rows if row["order_number"] == order_number)
    customers.sort(key=lambda customer: date_sort_key(customer["created_at"]), reverse=True)
    return customers


def get_customer_card(order_number):
    records = order_records(fetch_orders({"order_number": order_number}))
    for record in records:
        card = normalize_order(record, prefer_order_status=True)
        if card["order_number"] != order_number:
            continue

        return customer_card_from_record(record, card)
    return None


def whatsapp_number(value):
    number = re.sub(r"[\s().-]", "", str(value or ""))
    if number.startswith("00"):
        number = "+" + number[2:]
    if number.startswith(("+972", "972")):
        number = number.removeprefix("+").removeprefix("972")
    elif number.startswith("+"):
        return number[1:] if re.fullmatch(r"\+[1-9][0-9]{7,14}", number) else None
    local = number.removeprefix("0")
    if re.fullmatch(r"(?:[57][0-9]{8}|[23489][0-9]{7})", local):
        return "972" + local
    return None


def staff_contact(contact):
    return {key: (contact or {}).get(key) for key in ("name", "email", "phone")}


def customer_card_from_record(record, card=None):
    if card is None:
        card = normalize_order(record, prefer_order_status=True)
    payload = record["payload"]
    order = payload.get("order") or {}
    customer = payload.get("customer") or {}
    branch = payload.get("branch") or {}
    telephony = payload.get("telephony") or {}
    phone_range = list(dict.fromkeys(
        str(telephony[key]).strip()
        for key in ("phone_range_start", "phone_range_end")
        if telephony.get(key)
    ))
    discrete_numbers = telephony.get("discrete_phone_numbers")
    items = customer_card_items(payload)
    return {
        **card,
        "project_number": order.get("project_number"),
        "site_number": order.get("site_number"),
        "business_email": customer.get("business_email"),
        "mail_to_fax_emails": list(dict.fromkeys(
            unit["mail_to_fax_email"].strip()
            for unit in (payload.get("service_requirements") or {}).get("configured_units") or []
            if isinstance(unit, dict) and isinstance(unit.get("mail_to_fax_email"), str)
            and unit["mail_to_fax_email"].strip()
        )),
        "sales_agent": staff_contact(payload.get("sales_agent")),
        "project_manager": staff_contact(payload.get("project_manager")),
        "branch_name": branch.get("branch_name"),
        "branch_phone": branch.get("phone"),
        "contact_name": branch.get("contact_name"),
        "phone_range": " – ".join(phone_range),
        "phone_range_start": telephony.get("phone_range_start"),
        "discrete_phone_numbers": [
            str(number) for number in discrete_numbers
            if isinstance(number, (str, int)) and str(number).strip()
        ] if isinstance(discrete_numbers, list) else [],
        "items": items,
        "features": [item for item in items if item["is_feature"]],
    }


def sku_key(item):
    return str(item.get("sku") or "").strip().upper()


def centrex_licenses(card):
    total = 0
    for item in card.get("items") or []:
        if sku_key(item) != "HOT-000007":
            continue
        quantity = str(item.get("quantity") or 0).strip()
        if re.fullmatch(r"[0-9]{1,9}(?:\.0+)?", quantity):
            total += int(quantity.split(".", 1)[0])
    return total


def recording_export_sku(item):
    # Saved snapshots can predate additions to the studio catalog.
    key = sku_key(item)
    return key if key in RECORDING_OPENING_SKUS else None


def customer_card_items(payload):
    def item_key(item):
        sku = sku_key(item)
        return (item.get("order_item_id"), sku) if sku else None

    raw_items = [item for item in payload.get("order_items") or [] if isinstance(item, dict)]
    remaining = Counter(item_key(item) for item in raw_items)
    for item in payload.get("purchased_products") or []:
        if not isinstance(item, dict):
            continue
        key = item_key(item)
        if key is not None and remaining[key]:
            remaining[key] -= 1
        else:
            raw_items.append(item)

    items = [normalize_card_item(item) for item in raw_items]
    sms_items = [(raw, item) for raw, item in zip(raw_items, items) if item["is_sms"]]
    units = (payload.get("service_requirements") or {}).get("configured_units") or []
    for unit in units:
        if not isinstance(unit, dict):
            continue
        message = unit.get("sms_text")
        if not isinstance(message, str) or not message.strip():
            continue
        candidates = [item for raw, item in sms_items if matches_sms_unit(raw, unit)]
        if len(candidates) == 1:
            candidates[0]["sms_texts"].append(message)
    for raw, item in sms_items:
        tasks = sms_tasks(payload, raw.get("order_item_id"))
        if len(tasks) != 1 or len(item["sms_texts"]) > 1:
            continue
        task = tasks[0]
        completed = task.get("status") == "completed"
        value = (task.get("result" if completed else "configuration") or {}).get("sms_text")
        if isinstance(value, str) and value.strip():
            item["sms_texts"] = [value.strip()]
        if completed:
            item["sms_completed"] = True
    return items


def sms_tasks(payload, item_id):
    return [
        task for task in payload.get("technical_preparation") or []
        if item_id and task.get("task_type") == "sms"
        and any(source.get("order_item_id") == item_id for source in task.get("sources") or [])
    ]


def matches_sms_unit(item, unit):
    item_id = item.get("order_item_id")
    unit_id = unit.get("order_item_id")
    if item_id and unit_id and item_id != unit_id:
        return False
    item_products = {item.get("product_id"), item.get("component_product_id")} - {None, ""}
    unit_products = {unit.get("product_id"), unit.get("component_product_id")} - {None, ""}
    return not item_products or not unit_products or bool(item_products & unit_products)


def normalize_card_item(item):
    sku = item.get("sku")
    key = sku_key(item)
    catalog_name, product_type, group = PRODUCT_CATALOG.get(key, ("", "", ""))
    feature = SKU_FEATURES.get(key)
    if not feature:
        feature = " · ".join(dict.fromkeys(value for value in (group, product_type) if value))
    return {
        "name": item.get("product_name") or catalog_name or item.get("catalog_name"),
        "order_item_id": item.get("order_item_id"),
        "sku": sku,
        "feature": feature,
        "is_feature": key in SKU_FEATURES and key != "HOT-000007",
        "is_sms": key in SMS_SKUS,
        "recording_export_sku": recording_export_sku(item),
        "sms_texts": [],
        "quantity": item.get("quantity"),
    }

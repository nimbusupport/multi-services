import hashlib
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from gspread.exceptions import APIError

from services import nimbus_forms, nimbus_order_inbox


ISRAEL = ZoneInfo("Asia/Jerusalem")
CURSOR_ID = 2_000_000_001
CURSOR_KEY = "nimbus_recording_export_cursor"
ORDER_KEY = "nimbus_recording_export_order"


def build_row(card, sku):
    order_date = ""
    if card.get("created_at"):
        try:
            date = datetime.fromisoformat(card["created_at"].replace("Z", "+00:00"))
            order_date = (date.astimezone(ISRAEL) if date.tzinfo else date).strftime("%d/%m/%Y")
        except (AttributeError, ValueError):
            pass
    return [
        str(card.get("business_name") or ""),
        "",
        str(card.get("branch_phone") or ""),
        str(card.get("project_number") or ""),
        card["order_number"].rsplit("-", 1)[1],
        "",
        order_date,
        nimbus_forms.SKU_FEATURES[sku],
        "",
        "",
        "",
        str(card.get("business_email") or ""),
    ]


def order_key(value):
    text = str(value).strip()
    match = nimbus_forms.ORDER_NUMBER.fullmatch(text.upper())
    if match:
        text = text.rsplit("-", 1)[1]
    return str(int(text)) if nimbus_forms.ORDER_SUFFIX.fullmatch(text) else None


def existing_orders(worksheet):
    return {order_key(value) for value in worksheet.col_values(5)[1:]}


def order_metadata_id(key):
    number = int(key)
    if number < 1_000_000_000:
        return 1_000_000_000 + number
    digest = hashlib.sha256(key.encode("ascii")).digest()
    return 2_001_000_000 + int.from_bytes(digest[:4], "big") % 146_000_000


def create_metadata(metadata_id, key, value):
    return {"createDeveloperMetadata": {"developerMetadata": {
        "metadataId": metadata_id,
        "metadataKey": key,
        "metadataValue": value,
        "location": {"spreadsheet": True},
        "visibility": "DOCUMENT",
    }}}


def append_missing(spreadsheet, worksheet, rows):
    proposed = {order_key(row[4]): row for row in rows}
    if not proposed:
        return 0
    existing = existing_orders(worksheet)
    for attempt in range(2):
        pending = {key: row for key, row in proposed.items() if key not in existing}
        if not pending:
            return 0
        # Sheets applies the unique metadata claims and row append together.
        requests = [create_metadata(order_metadata_id(key), ORDER_KEY, key) for key in pending]
        requests.append({"appendCells": {
            "sheetId": worksheet.id,
            "fields": "userEnteredValue",
            "rows": [
                {"values": [
                    {"userEnteredValue": {"stringValue": value}} if value else {}
                    for value in row
                ]}
                for row in pending.values()
            ],
        }})
        try:
            spreadsheet.batch_update({"requests": requests})
            return len(pending)
        except APIError:
            current = existing_orders(worksheet)
            if attempt or not (current - existing) & pending.keys():
                raise
            existing = current


def read_cursor(spreadsheet):
    matches = spreadsheet.fetch_sheet_metadata(params={
        "fields": "developerMetadata(metadataId,metadataKey,metadataValue)",
    }).get("developerMetadata", [])
    for entry in matches:
        if entry.get("metadataId") == CURSOR_ID and entry.get("metadataKey") == CURSOR_KEY:
            cursor = entry.get("metadataValue", "")
            if not nimbus_forms.CHANGE_CURSOR.fullmatch(cursor):
                raise RuntimeError("Invalid studio export cursor")
            return cursor
    return None


def store_cursor(spreadsheet, previous, cursor):
    if cursor == (previous or "0"):
        return
    if previous is None:
        request = create_metadata(CURSOR_ID, CURSOR_KEY, cursor)
    else:
        request = {"updateDeveloperMetadata": {
            "dataFilters": [{"developerMetadataLookup": {"metadataId": CURSOR_ID, "metadataValue": previous}}],
            "developerMetadata": {"metadataValue": cursor},
            "fields": "metadataValue",
        }}
    try:
        spreadsheet.batch_update({"requests": [request]})
    except APIError:
        if previous is not None or read_cursor(spreadsheet) is None:
            raise


def sync(spreadsheet, worksheet, *, budget_seconds=200):
    previous = read_cursor(spreadsheet)
    after = previous or "0"
    deadline = time.monotonic() + budget_seconds
    records_by_order = {}
    has_more = True
    while time.monotonic() < deadline:
        try:
            records, after, has_more = nimbus_forms.load_change_page(after)
        except nimbus_forms.FormsRateLimitError as exc:
            pause = max(1, int(exc.retry_after)) if exc.retry_after.isdecimal() else 60
            if time.monotonic() + pause >= deadline:
                break
            time.sleep(pause)
            continue
        for record in records:
            order = record["payload"].get("order") or {}
            number = order.get("order_number") or record.get("order_number")
            records_by_order[number] = record
        if not has_more:
            break
        time.sleep(2)

    existing = existing_orders(worksheet)
    rows = []
    for number, record in records_by_order.items():
        if order_key(number) in existing:
            continue
        card = nimbus_forms.customer_card_from_record(record)
        sku = next((item["recording_export_sku"] for item in card["features"] if item["recording_export_sku"]), None)
        if sku:
            rows.append(build_row(card, sku))

    added = append_missing(spreadsheet, worksheet, rows)
    store_cursor(spreadsheet, previous, after)
    return {"added": added, "scanned": len(records_by_order), "has_more": has_more}


def sync_inbox(spreadsheet, worksheet, request):
    existing = existing_orders(worksheet)
    cursor = "0"
    rows = []
    scanned = 0
    while cursor is not None:
        snapshots, cursor = nimbus_order_inbox.page(request, cursor, limit=100)
        scanned += len(snapshots)
        for snapshot in snapshots:
            card = snapshot["card"]
            if order_key(card["order_number"]) in existing:
                continue
            sku = next((item["recording_export_sku"] for item in card["features"] if item["recording_export_sku"]), None)
            if sku:
                rows.append(build_row(card, sku))
    return {"added": append_missing(spreadsheet, worksheet, rows), "scanned": scanned, "has_more": False}

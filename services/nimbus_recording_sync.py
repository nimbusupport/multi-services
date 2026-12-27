import hashlib
import time
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from gspread.exceptions import APIError

from services import nimbus_forms, nimbus_order_inbox
from services.nimbus_export_details import ProjectIndex, company_id


ISRAEL = ZoneInfo("Asia/Jerusalem")
CURSOR_ID = 2_000_000_001
CURSOR_KEY = "nimbus_recording_export_cursor"
ORDER_KEY = "nimbus_recording_export_order"
BRANCH_KEY = "nimbus_recording_export_branch"


def export_project_number(card):
    number = card.get("project_number")
    value = "" if number is None else str(number).strip()
    return value if value.isascii() and value.isdigit() and value.strip("0") else ""


def export_order_date(card):
    order_date = ""
    if card.get("created_at"):
        try:
            date = datetime.fromisoformat(card["created_at"].replace("Z", "+00:00"))
            order_date = (date.astimezone(ISRAEL) if date.tzinfo else date).strftime("%d/%m/%Y")
        except (AttributeError, ValueError):
            pass
    return order_date


def build_row(card, sku):
    return [
        str(card.get("business_name") or ""),
        str(card.get("business_id") or "").strip(),
        str(card.get("branch_phone") or ""),
        export_project_number(card),
        card["order_number"].rsplit("-", 1)[1],
        str((card.get("project_manager") or {}).get("name") or "").strip(),
        export_order_date(card),
        nimbus_forms.SKU_FEATURES[sku].removeprefix("הקלטת פתיח "),
        "",
        "",
        "",
        str(card.get("business_email") or ""),
        "",
        str(card.get("site_number") or "").strip(),
    ]


def order_key(value):
    text = str(value).strip()
    match = nimbus_forms.ORDER_NUMBER.fullmatch(text.upper())
    if match:
        text = text.rsplit("-", 1)[1]
    return str(int(text)) if nimbus_forms.ORDER_SUFFIX.fullmatch(text) else None


def existing_orders(worksheet):
    return {order_key(value) for value in worksheet.col_values(5)[1:]}


def branch_key(value):
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


def branch_index(cards):
    branches = {}
    for card in cards:
        name = branch_key(card.get("branch_name"))
        if name:
            branches.setdefault(order_key(card["order_number"]), set()).add(name)
    return branches


def studio_sheet_keys(worksheet, known_branches):
    orders = set()
    branches = set()
    for row in worksheet.get("A2:E"):
        if not row:
            continue
        number = order_key(row[4]) if len(row) > 4 else None
        if number:
            orders.add(number)
        branches.update(known_branches.get(number) or {branch_key(row[0])})
    return orders, branches


def branch_metadata_id(key):
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return 100_000_000 + int.from_bytes(digest[:8], "big") % 900_000_000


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


def missing_candidates(candidates, existing, branches):
    pending = {}
    selected_branches = set()
    for name, row in candidates:
        key = order_key(row[4])
        if not name or key in existing or key in pending or name in branches or name in selected_branches:
            continue
        pending[key] = (name, row)
        selected_branches.add(name)
    return pending


def available_marker_id(original, occupied):
    # A row deletion does not remove spreadsheet-level metadata. Concurrent
    # restores must choose the same replacement ID so only one batch can win.
    candidate = original
    attempt = 0
    while candidate in occupied:
        attempt += 1
        digest = hashlib.sha256(f"restore:{original}:{attempt}".encode()).digest()
        candidate = 1 + int.from_bytes(digest[:8], "big") % 99_999_999
    occupied.add(candidate)
    return candidate


def append_missing(spreadsheet, worksheet, candidates, known_branches, *, dry_run=False, restore=False):
    if not candidates:
        return 0
    # Read markers before rows, so a concurrent insert will be visible or
    # conflict atomically. Only an explicit export may restore a deleted row.
    metadata = spreadsheet.fetch_sheet_metadata(params={"fields": "developerMetadata(metadataId)"})
    occupied = {item["metadataId"] for item in metadata.get("developerMetadata", [])}
    if not restore:
        cancelled = spreadsheet.worksheet("ביטולים").get("C:F")
        if not cancelled or cancelled[0][1:4] != ["מס הזמנה נימבוס", "סטטוס", "מקור גיליון"]:
            raise RuntimeError("Unexpected cancellations headers")
        excluded = {(order_key(r[1]), r[0].strip()) for r in cancelled[1:]
                    if len(r) >= 4 and r[3].strip() in {"הקלטת פתיח - אולפן", "- אולפן"}}
        candidates = [(name, row) for name, row in candidates
                      if order_metadata_id(order_key(row[4])) not in occupied
                      and branch_metadata_id(name) not in occupied
                      and (order_key(row[4]), row[3]) not in excluded
                      and (order_key(row[4]), "") not in excluded]
    existing, branches = studio_sheet_keys(worksheet, known_branches)
    for attempt in range(2):
        pending = missing_candidates(candidates, existing, branches)
        if not pending or dry_run:
            return len(pending)
        reserved = occupied.copy()
        requests = [create_metadata(available_marker_id(order_metadata_id(key), reserved), ORDER_KEY, key)
                    for key in pending]
        requests.extend(create_metadata(available_marker_id(branch_metadata_id(name), reserved), BRANCH_KEY, key)
                        for key, (name, _) in pending.items())
        requests.append({"appendCells": {
            "sheetId": worksheet.id,
            "fields": "userEnteredValue",
            "rows": [
                {"values": [
                    {"userEnteredValue": {"stringValue": value}} if value else {}
                    for value in row
                ]}
                for _, row in pending.values()
            ],
        }})
        try:
            spreadsheet.batch_update({"requests": requests})
            return len(pending)
        except APIError:
            current, current_branches = studio_sheet_keys(worksheet, known_branches)
            if attempt or not (current & pending.keys() or current_branches & {name for name, _ in pending.values()}):
                raise
            existing, branches = current, current_branches


def recording_candidates(cards):
    def order_date(card):
        timestamp = nimbus_forms.date_sort_key(card.get("created_at"))
        return timestamp == float("-inf"), timestamp, card["order_number"]

    candidates = []
    cards = sorted(cards, key=order_date)
    index = ProjectIndex(cards)
    for card in cards:
        card = index.for_export(card)
        if not export_project_number(card):
            continue
        name = branch_key(card.get("branch_name"))
        sku = next(filter(None, map(nimbus_forms.recording_export_sku, card["features"])), None)
        if name and sku:
            candidates.append((name, build_row(card, sku)))
    return candidates


def studio_status(card, rows):
    """A studio delivery is not the same as completion in the customer's system."""
    order = card["order_number"]
    key = order_key(order)
    project = export_project_number(card)
    business = company_id(card.get("business_id"))
    matches = []
    for row in rows:  # B:I
        if len(row) < 4 or not key or order_key(row[3]) != key:
            continue
        if str(row[3]).strip().upper().startswith("ORD-") and str(row[3]).strip().upper() != order:
            continue
        if project and row[2].strip() and row[2].strip() != project:
            continue
        if business and company_id(row[0]) and company_id(row[0]) != business:
            continue
        matches.append(row[7].strip() if len(row) > 7 else "")
    if len(matches) != 1 or matches[0] == "סטטוס":
        return ""
    return "ממתין להטמע" if matches[0] == "בוצע" else matches[0]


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

    cards = [
        nimbus_forms.customer_card_from_record(record)
        for number, record in records_by_order.items()
        if isinstance(number, str) and nimbus_forms.ORDER_NUMBER.fullmatch(number)
    ]
    added = append_missing(spreadsheet, worksheet, recording_candidates(cards), branch_index(cards))
    store_cursor(spreadsheet, previous, after)
    return {"added": added, "scanned": len(records_by_order), "has_more": has_more}


def inbox_cards(request, select="id,card"):
    cursor = "0"
    while cursor is not None:
        snapshots, cursor = nimbus_order_inbox.page(request, cursor, limit=100, select=select)
        for snapshot in snapshots:
            yield snapshot.get("card", snapshot)


def sync_inbox(spreadsheet, worksheet, request):
    cards = list(inbox_cards(request))
    added = append_missing(spreadsheet, worksheet, recording_candidates(cards), branch_index(cards))
    return {"added": added, "scanned": len(cards), "has_more": False}

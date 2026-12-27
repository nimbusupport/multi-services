"""Export bot and human answering service orders to their respective sheets."""

import re

from collections import defaultdict
from datetime import datetime, timedelta

from services import nimbus_features, nimbus_forms, nimbus_order_inbox
from services.nimbus_export_details import ProjectIndex
from services.nimbus_recording_sync import (
    ISRAEL, export_order_date, export_project_number, inbox_cards, order_key,
)


BOT_SKUS = {"HOT-000515", "HOT-000055"}
HUMAN_SKUS = {"HOT-000054"}


def mobile_number(value):
    digits = nimbus_forms.whatsapp_number(value)
    if digits and re.fullmatch(r"9725[0-9]{8}", digits):
        return "0" + digits[3:]
    return ""


def service_orders(cards, skus):
    orders = {}
    cards = sorted(cards, key=lambda c: nimbus_forms.date_sort_key(c.get("created_at")))
    index = ProjectIndex(cards)
    for card in cards:
        if not any(nimbus_forms.sku_key(item) in skus for item in card.get("items") or []):
            continue
        card = index.for_export(card)
        project = export_project_number(card)
        mobile = mobile_number(card.get("phone")) or mobile_number(card.get("branch_phone"))
        if not mobile or not project:
            continue
        number = card["order_number"].rsplit("-", 1)[-1]
        key = order_key(number)
        if not key or key in orders:
            continue
        orders[key] = [
            card.get("business_name"),
            card.get("business_id"),
            mobile,
            project,
            number,
            (card.get("project_manager") or {}).get("name"),
            export_order_date(card),
            (card.get("sales_agent") or {}).get("email"),
            *([str(card["site_number"]).strip()] if card.get("site_number") else []),
        ]
    return orders


def update_cells(sheet_id, start, column, rows):
    style = {"textFormat": {"fontFamily": "Arial", "fontSize": 10, "bold": False},
             "wrapStrategy": "WRAP"}
    return {"updateCells": {
        "start": {"sheetId": sheet_id, "rowIndex": start, "columnIndex": column},
        "fields": ("userEnteredValue,userEnteredFormat.textFormat.fontFamily,"
                   "userEnteredFormat.textFormat.fontSize,userEnteredFormat.textFormat.bold,"
                   "userEnteredFormat.wrapStrategy"),
        "rows": [{"values": [
            {"userEnteredFormat": style,
             "userEnteredValue": {"stringValue": str(value).strip()} if value is not None else {}}
            for value in row
        ]} for row in rows],
    }}


def bot_orders(cards):
    return service_orders(cards, BOT_SKUS)


def pending_customers(sheet):
    # Read the displayed DID and its effective (including conditional) color together.
    title = sheet.title.replace("'", "''")
    metadata = sheet.spreadsheet.fetch_sheet_metadata(params={
        "ranges": [f"'{title}'!{columns}" for columns in ("A2:B", "E2:E", "O2:P", "S2:S")],
        "fields": "sheets(data(startColumn,rowData(values(formattedValue,effectiveFormat(backgroundColor)))))",
    })
    grids = {grid.get("startColumn", 0): grid.get("rowData", [])
             for grid in metadata["sheets"][0]["data"]}

    def cell(column, index, offset=0):
        rows = grids.get(column, [])
        values = rows[index].get("values", []) if index < len(rows) else []
        return values[offset] if offset < len(values) else {}

    customers = []
    completed = defaultdict(list)
    for index in range(len(grids[14])):
        did_cell = cell(14, index)
        did = did_cell.get("formattedValue", "").strip()
        done = cell(14, index, 1).get("formattedValue", "").strip().lower()
        if not did:
            continue
        name = cell(0, index).get("formattedValue", "").strip()
        order_number = cell(4, index).get("formattedValue", "").strip()
        number = re.sub(r"\D", "", did).lstrip("0")
        if done == "true":
            if number and name:
                completed[number].append({
                    "name": name, "row": index + 2, "order_number": order_number,
                    "domain": cell(18, index).get("formattedValue", "").strip(),
                })
            continue
        color = did_cell.get("effectiveFormat", {}).get("backgroundColor", {})
        in_use = color.get("red", 0) >= 0.8 and max(color.get("green", 0), color.get("blue", 0)) <= 0.3
        customers.append({
            "row": index + 2,
            "name": name,
            "client_id": cell(0, index, 1).get("formattedValue", "").strip(),
            "order_number": order_number,
            "did": did if did.startswith("0") else "0" + did,
            "did_in_use": in_use,
            "previous_businesses": list(reversed(completed[number])) if in_use else [],
            "domain": "",
            "status": "ממתין",
        })
    return customers


def pending_domains(request, numbers):
    # Sheets can drop leading zeros from the order number in column E.
    variants = {}
    for number in numbers:
        key = order_key(number)
        if key:
            variants[number] = {number.rsplit("-", 1)[-1], key, key.zfill(5)}
    suffixes = sorted({suffix for values in variants.values() for suffix in values})
    domains = {}
    for start in range(0, len(suffixes), 100):
        domains.update(nimbus_order_inbox.domains_by_suffix(request, suffixes[start:start + 100]))
    result = {}
    for number, values in variants.items():
        matches = values.intersection(domains)
        if len(matches) == 1:
            result[number] = domains[matches.pop()]
    return result


def append_missing(spreadsheet, worksheet, orders, *, human=False, dry_run=False):
    if not orders:
        return 0
    rows = worksheet.get("A:R", value_render_option="FORMULA")
    email_column = 11 if human else 9
    if not rows or len(rows[0]) <= email_column or rows[0][4].strip() != "מס הזמנה נימבוס":
        raise RuntimeError("Unexpected answering service sheet header")
    if human and rows[0][email_column].strip() != "מייל מתל":
        raise RuntimeError("Unexpected human service email column")
    existing = {order_key(row[4]) for row in rows[1:] if len(row) > 4}
    if any(len(row) > 4 and str(row[4]).startswith("=") for row in rows[1:]):
        existing.update(order_key(value) for value in worksheet.col_values(5)[1:])
    if not human and any(key not in existing for key in orders):
        cancelled = spreadsheet.worksheet("ביטולים").get("C:F")
        if not cancelled or cancelled[0][1:4] != ["מס הזמנה נימבוס", "סטטוס", "מקור גיליון"]:
            raise RuntimeError("Unexpected cancellations headers")
        for row in cancelled[1:]:
            if len(row) < 4 or row[3].strip() != "שירות מענה - בוט":
                continue
            key = order_key(row[1])
            if key in orders and (not row[0].strip() or row[0].strip() == orders[key][3]):
                existing.add(key)
    pending = [row for key, row in orders.items() if key not in existing]
    if not pending or dry_run:
        return len(pending)
    if human:
        # N/O contain preset checkboxes and timestamps. A populated row can follow
        # hundreds of blank rows, so find a free block without moving existing rows.
        start = 1
        for index, row in enumerate(rows[1:], 1):
            if index - start >= len(pending):
                break
            if any(value != "" for value in row[:13] + row[15:]) or (len(row) > 13 and row[13]):
                start = index + 1
    else:
        # P and Q are prefilled even for unused bot rows.
        start = max(i for i, row in enumerate(rows, 1)
                    if any(value != "" for value in row[:15] + row[17:]))
    requests = []
    extra = start + len(pending) - worksheet.row_count
    if extra > 0:
        requests.append({"appendDimension": {
            "sheetId": worksheet.id, "dimension": "ROWS", "length": extra,
        }})
    requests.extend([
        update_cells(worksheet.id, start, 0, [row[:7] for row in pending]),
        update_cells(worksheet.id, start, email_column, [row[7:8] for row in pending]),
    ])
    if any(len(row) > 8 for row in pending):
        site_column = 15 if human else 17
        if len(rows[0]) <= site_column or rows[0][site_column].strip() != "מספר אתר":
            raise RuntimeError("Unexpected service site column")
        requests.append(update_cells(worksheet.id, start, site_column, [row[8:9] for row in pending]))
    spreadsheet.batch_update({"requests": requests})
    return len(pending)


def bot_snapshots(request):
    cursor = "0"
    while cursor is not None:
        rows, cursor = nimbus_order_inbox.page(
            request, cursor, limit=100,
            select=f"id,order_id,card,receipts:{nimbus_features.STATUS}(feature_key)",
        )
        yield from rows


def completion_time(row):
    # Unformatted Sheets dates are serial days in the spreadsheet's local time.
    for value in (row[5], row[13] if len(row) > 13 else None):  # I, then Q
        if isinstance(value, (int, float)) and 30000 < value < 100000:
            return datetime(1899, 12, 30, tzinfo=ISRAEL) + timedelta(days=value)
        if isinstance(value, str):
            try:
                return datetime.strptime(value.strip(), "%d/%m/%Y").replace(tzinfo=ISRAEL)
            except ValueError:
                pass
    return datetime.now(ISRAEL)


def bot_completions(worksheet, snapshots):
    rows = worksheet.get("D:Q", value_render_option="UNFORMATTED_VALUE")
    if (not rows or len(rows[0]) < 13 or rows[0][1].strip() != "מס הזמנה נימבוס"
            or rows[0][12].strip().lower() != "checkbox"):
        raise RuntimeError("Unexpected bot order or checkbox column")
    by_number = defaultdict(list)
    for snapshot in snapshots:
        by_number[order_key(snapshot["card"]["order_number"])].append(snapshot)

    pending = {}
    for row in rows[1:]:
        if len(row) < 13 or str(row[12]).strip().lower() != "true":
            continue
        number = str(row[1]).strip().upper()
        key = order_key(number)
        if not key:
            continue
        matches = by_number.get(key, [])
        if nimbus_forms.ORDER_NUMBER.fullmatch(number):
            matches = [s for s in matches if s["card"]["order_number"] == number]
        if len(matches) != 1:
            continue
        snapshot = matches[0]
        card = snapshot["card"]
        project = export_project_number(card)
        sheet_project = str(row[0] or "").strip()
        if sheet_project and project and sheet_project != project:
            continue
        stamp = completion_time(row)
        created = nimbus_forms.date_sort_key(card.get("created_at"))
        if created >= (stamp + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp():
            continue
        done = {r["feature_key"] for r in snapshot.get("receipts") or []}
        for feature_key, item in nimbus_features.feature_items(card.get("features")):
            if nimbus_forms.sku_key(item) not in nimbus_features.SERVICES["bot"] or feature_key in done:
                continue
            pending.setdefault((snapshot["order_id"], feature_key), {
                "order_id": snapshot["order_id"], "feature_key": feature_key,
                "confirmed_at": stamp.isoformat(),
            })
    return list(pending.values())


def sync_bot_completions(worksheet, snapshots, request):
    receipts = bot_completions(worksheet, snapshots)
    if receipts:
        request("POST", nimbus_features.STATUS, json_body=receipts, prefer="resolution=ignore-duplicates")
    return len(receipts)


def sync_inbox(spreadsheet, worksheet, request, *, human=False):
    if human:
        cards = list(inbox_cards(request))
    else:
        snapshots = list(bot_snapshots(request))
        cards = [s["card"] for s in snapshots]
        completed = sync_bot_completions(worksheet, snapshots, request)
    orders = service_orders(cards, HUMAN_SKUS if human else BOT_SKUS)
    added = append_missing(spreadsheet, worksheet, orders, human=human)
    result = {"scanned": len(cards), "matched": len(orders), "added": added}
    if not human:
        result["completed"] = completed
    return result

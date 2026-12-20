"""Export bot and human answering service orders to their respective sheets."""

import re

from services import nimbus_forms
from services.nimbus_recording_sync import (
    export_order_date, export_project_number, inbox_cards, order_key,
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
    for card in sorted(cards, key=lambda c: nimbus_forms.date_sort_key(c.get("created_at"))):
        if not any(nimbus_forms.sku_key(item) in skus for item in card.get("items") or []):
            continue
        project = export_project_number(card)
        mobile = mobile_number(card.get("phone")) or mobile_number(card.get("branch_phone"))
        if not mobile or not re.fullmatch(r"[0-9]+", project) or not project.strip("0"):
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


def append_missing(spreadsheet, worksheet, orders, *, human=False):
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
    pending = [row for key, row in orders.items() if key not in existing]
    if not pending:
        return 0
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
        update_cells(worksheet.id, start, email_column, [row[7:] for row in pending]),
    ])
    spreadsheet.batch_update({"requests": requests})
    return len(pending)


def sync_inbox(spreadsheet, worksheet, request, *, human=False):
    cards = list(inbox_cards(request))
    orders = service_orders(cards, HUMAN_SKUS if human else BOT_SKUS)
    added = append_missing(spreadsheet, worksheet, orders, human=human)
    return {"scanned": len(cards), "matched": len(orders), "added": added}

"""Export Nimbus bot orders to the existing customer sheet."""

from services import nimbus_forms
from services.nimbus_recording_sync import (
    export_order_date, export_project_number, inbox_cards, order_key,
)


BOT_SKUS = {"HOT-000515", "HOT-000055"}


def bot_orders(cards):
    orders = {}
    for card in sorted(cards, key=lambda c: nimbus_forms.date_sort_key(c.get("created_at"))):
        if not any(nimbus_forms.sku_key(item) in BOT_SKUS for item in card.get("items") or []):
            continue
        number = card["order_number"].rsplit("-", 1)[-1]
        key = order_key(number)
        if not key or key in orders:
            continue
        orders[key] = [
            card.get("business_name"),
            card.get("business_id"),
            card.get("phone") or card.get("branch_phone"),
            export_project_number(card),
            number,
            (card.get("project_manager") or {}).get("name"),
            export_order_date(card),
            (card.get("sales_agent") or {}).get("email"),
        ]
    return orders


def update_cells(sheet_id, start, column, rows):
    return {"updateCells": {
        "start": {"sheetId": sheet_id, "rowIndex": start, "columnIndex": column},
        "fields": "userEnteredValue",
        "rows": [{"values": [
            {"userEnteredValue": {"stringValue": str(value).strip()}} if value is not None else {}
            for value in row
        ]} for row in rows],
    }}


def append_missing(spreadsheet, worksheet, orders):
    if not orders:
        return 0
    rows = worksheet.get("A:R", value_render_option="FORMULA")
    if not rows or len(rows[0]) < 10 or rows[0][4].strip() != "מס הזמנה נימבוס":
        raise RuntimeError("Unexpected bot sheet header")
    existing = {order_key(row[4]) for row in rows[1:] if len(row) > 4}
    if any(len(row) > 4 and str(row[4]).startswith("=") for row in rows[1:]):
        existing.update(order_key(value) for value in worksheet.col_values(5)[1:])
    pending = [row for key, row in orders.items() if key not in existing]
    if not pending:
        return 0
    # P and Q are prefilled even for unused rows. Preserve them and all workflow fields.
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
        update_cells(worksheet.id, start, 9, [row[7:] for row in pending]),
    ])
    spreadsheet.batch_update({"requests": requests})
    return len(pending)


def sync_inbox(spreadsheet, worksheet, request):
    cards = list(inbox_cards(request))
    orders = bot_orders(cards)
    added = append_missing(spreadsheet, worksheet, orders)
    return {"scanned": len(cards), "matched": len(orders), "added": added}

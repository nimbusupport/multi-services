"""One-way SMS order export. The SMS worksheet is never a provisioning queue."""
from collections import Counter
from datetime import datetime

from services import nimbus_bot_sync as bot, nimbus_features as features, nimbus_forms as forms
from services import nimbus_order_inbox as inbox, nimbus_recording_sync as studio
from services.nimbus_export_details import ProjectIndex

SMS = "SMS"
CANCEL = "ביטולים"
DONE = "בוצע"
PENDING = "ממתין"
NO_TEXT = "לא הועבר נוסח"
SELECT = (f"id,order_id,card,customer_domain,receipts:{features.STATUS}"
          "(feature_key,forms_pending,confirmed_at,domain)")


def snapshots(request):
    rows, cursor = [], "0"
    while cursor is not None:
        batch, cursor = inbox.page(request, cursor, limit=100, select=SELECT)
        rows.extend(batch)
    return rows


def local_date(value):
    if value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(studio.ISRAEL)
        except (ValueError, AttributeError):
            return None


def waiting_status(text):
    return PENDING if text.replace("\u200b", "").replace("\ufeff", "").strip() else NO_TEXT


def order_row(snapshot, now):
    card = snapshot["card"]
    project = studio.export_project_number(card)
    created = local_date(card.get("created_at"))
    if not project or not created or not any(forms.sku_key(i) in forms.SMS_SKUS for i in card.get("features") or []):
        return None
    receipts = snapshot.get("receipts") or []
    items = [item for item in features.with_status(card, receipts)["features"]
             if forms.sku_key(item) in forms.SMS_SKUS]
    if not items:
        return None
    done = all(item["completed"] for item in items)
    keys = {key for item in items for key, _ in features.messages(item["feature_key"], item)}
    matches = [r for r in receipts if r["feature_key"] in keys and not r.get("forms_pending")]
    latest = max(matches, key=lambda r: r.get("confirmed_at") or "", default={})
    when = local_date(latest.get("confirmed_at")) if done else None
    text = "\n".join(t for item in items for _, t in features.messages(item["feature_key"], item))
    domain = latest.get("domain") or snapshot.get("customer_domain") or card.get("domain_number")
    phone = bot.mobile_number(card.get("phone")) or bot.mobile_number(card.get("branch_phone"))
    return [
        card.get("business_name"), card.get("business_id"), phone, project,
        card["order_number"].rsplit("-", 1)[-1], (card.get("project_manager") or {}).get("name"),
        created.strftime("%d/%m/%Y"), DONE if done else waiting_status(text), when.strftime("%d/%m/%Y") if when else "",
        text, "", "", (card.get("sales_agent") or {}).get("email"), "", card.get("site_number"), "",
        (when or now).strftime("%d/%m/%Y %H:%M"), domain or "",
    ]


AGENTS = "Nimbus_SalesAgents"
AGENT_HEADERS = ["מס הזמנה נימבוס", "מס פרויקט הוט", 'מת"ל']


def fill_agents(sheet, data, *, dry_run=False):
    rows = sheet.get("A:S", value_render_option="FORMULA")
    if not rows or len(rows[0]) < 5 or rows[0][4].strip() != AGENT_HEADERS[0]:
        return None
    positions = [i for i, title in enumerate(rows[0]) if str(title).strip() in ('מת"ל', 'מת״ל', 'מתל')]
    if not positions and sheet.title == "שירות מענה - בוט" and len(rows[0]) > 12 and rows[0][12].strip() == "מייל מתל":
        positions = [12]
    if len(positions) != 1:
        return None
    pos = positions[0]
    column = chr(ord("A")+pos)
    index = {}
    for number, project, agent in data:
        index.setdefault(studio.order_key(number), []).append((number, project, agent))
    updates = []
    for i, row in enumerate(rows[1:], 2):
        if len(row) < 5 or (len(row) > pos and str(row[pos]).strip()):
            continue
        number, project = str(row[4]).strip().upper(), str(row[3]).strip()
        matches = [a for n, p, a in index.get(studio.order_key(number), [])
                   if (not number.startswith("ORD-") or n == number)
                   and (not project or not p or p == project)]
        if len(matches) == 1 and matches[0]:
            updates.append({"range": f"{column}{i}", "values": [[matches[0]]]})
    if updates and not dry_run:
        sheet.batch_update(updates, value_input_option="RAW")
    return len(updates)


def sync_agents(book, snapshots, *, now=None):
    """Refresh only from a full Nimbus snapshot, never a single completion."""
    from gspread.exceptions import WorksheetNotFound

    now = now or datetime.now(studio.ISRAEL)
    data, current = [], []
    for snapshot in snapshots:
        card = snapshot["card"]
        number = str(card.get("order_number") or "").strip()
        agent = card.get("sales_agent") or {}
        value = str(agent.get("name") or "").strip() or str(agent.get("email") or "").strip()
        if studio.order_key(number) and card.get("features"):
            data.append([number, studio.export_project_number(card), value])
            created = local_date(card.get("created_at"))
            if created and (created.year, created.month) == (now.year, now.month) and data[-1][1]:
                current.append(data[-1])
    if not data:
        return 0
    values = [AGENT_HEADERS] + sorted(data)
    try:
        sheet = book.worksheet(AGENTS)
    except WorksheetNotFound:
        sheet = book.add_worksheet(title=AGENTS, rows=max(1000, len(values)), cols=3)
        sheet.hide()
    old = sheet.get("A:C")
    if any(old) and old[0] != AGENT_HEADERS:
        raise RuntimeError("Unexpected Nimbus sales agent headers")
    if [r + [""] * (3-len(r)) for r in old] != values:
        if sheet.row_count < len(values):
            sheet.add_rows(len(values) - sheet.row_count)
        sheet.update(range_name="A1", values=values + [[""] * 3] * max(0, len(old)-len(values)), raw=True)
    for title in (SMS, "הקלטת פתיח - אולפן", "שירות מענה - בוט"):
        fill_agents(book.worksheet(title), current)
    return len(data)


def matching_rows(rows, values):
    """Short order numbers can repeat for unrelated customers in the legacy ledger."""
    business = str(values[1] or "").strip().lstrip("0")
    project = values[3]
    matches = []
    for index, row in rows:
        old_business = row[1].strip().lstrip("0")
        old_project = row[3].strip()
        if (business and old_business and business != old_business
                and project and old_project and project != old_project):
            continue
        matches.append((index, row))
    return matches


def sync(book, snapshots, *, dry_run=False, status_only=False, now=None, refresh_agents=False, all_months=False):
    now = now or datetime.now(studio.ISRAEL)
    sheet = book.worksheet(SMS)
    data = sheet.get("A:R")
    headers = {4: "מס הזמנה נימבוס", 7: "סטטוס", 9: "טקסט לSMS", 14: "מספר אתר",
               16: "תאריך שינוי סטטוס", 17: "דומיין"}
    if not data or any(len(data[0]) <= i or data[0][i].strip() != title for i, title in headers.items()):
        raise RuntimeError("Unexpected SMS sheet headers")
    rows = book.worksheet(CANCEL).get("D:F")
    if not rows or rows[0][:3] != ["מס הזמנה נימבוס", "סטטוס", "מקור גיליון"]:
        raise RuntimeError("Unexpected cancellations headers")
    cancelled = {studio.order_key(r[0]) for r in rows[1:] if len(r) >= 3 and r[2].strip() == SMS}
    existing = {}
    for index, row in enumerate(data[1:], 2):
        key = studio.order_key(row[4]) if len(row) > 4 else None
        if key:
            existing.setdefault(key, []).append((index, row + [""] * max(0, 18-len(row))))

    pending, updates = [], []
    projects = ProjectIndex(s["card"] for s in snapshots)
    keys = Counter(studio.order_key(s["card"]["order_number"]) for s in snapshots)
    for snapshot in snapshots:
        card = snapshot["card"]
        key = studio.order_key(card["order_number"])
        if not key or key in cancelled or keys[key] != 1:
            continue
        values = order_row({**snapshot, "card": projects.for_export(card)}, now)
        if not values:
            continue
        matches = matching_rows(existing.get(key, []), values)
        if not matches:
            # Confirmation can arrive before the first nightly export, even across a month boundary.
            month = now.strftime("%m/%Y")
            completed = values[7] == DONE
            if (status_only and completed) or (not status_only and (
                all_months or values[6][3:] == month or (completed and values[8][3:] == month)
            )):
                pending.append(values)
            continue
        if len(matches) != 1:
            continue
        # Existing rows keep the original order's data, never another order's fields.
        values = order_row(snapshot, now)
        if not values:
            continue
        index, old = matches[0]
        if old[3].strip() and old[3].strip() != values[3]:
            continue
        status = old[7].strip()
        if status in ("מבוטל", "לא מעוניין", "כפילות"):
            continue
        def change(col, value):
            updates.append({"range": f"{col}{index}", "values": [[str(value)]]})
        if values[7] == DONE and status != DONE:
            change("H", DONE)
            if values[8] and not old[8].strip():
                change("I", values[8])
            change("Q", values[16])
        if not status_only:
            if values[14] and not old[14].strip():
                change("O", values[14])
            text = old[9]
            if waiting_status(text) == NO_TEXT and waiting_status(values[9]) == PENDING and status != DONE:
                text = values[9]
                change("J", text)
            if values[7] != DONE and status in ("", PENDING, NO_TEXT) and not old[8].strip():
                desired = waiting_status(text)
                if status != desired:
                    change("H", desired)
                    change("Q", values[16])
            if values[17] and not old[17].strip():
                change("R", values[17])
    # The previous Apps Script deletes different orders with the same company ID.
    # Only the replacement installer creates this named range.
    if pending and not dry_run and not any(
        # Sheets can omit the default sheetId (0) from a named range.
        n.get("name") == "NimbusSmsReady" and n["range"].get("sheetId", 0) == sheet.id
        for n in book.list_named_ranges()
    ):
        return {"orders": 0, "updated_cells": 0, "waiting_for_installNimbusAutomation": len(pending)}
    if updates and not dry_run:
        sheet.batch_update(updates, value_input_option="RAW")
    if pending and not dry_run:
        pending.sort(key=lambda row: row[6])
        cells = bot.update_cells(sheet.id, 0, 0, pending)["updateCells"]
        book.batch_update({"requests": [{"appendCells": {
            "sheetId": sheet.id, "fields": cells["fields"], "rows": cells["rows"],
        }}]})
    if refresh_agents and not dry_run and not status_only:
        sync_agents(book, snapshots, now=now)
    return {"orders": len(pending), "updated_cells": len(updates)}


def mark_completed(request, book, order_ids):
    ids = sorted(set(order_ids))
    if not ids:
        return
    records = []
    for i in range(0, len(ids), 40):
        records.extend(request("GET", inbox.TABLE, params={
            "select": SELECT, "order_id": "in.(" + ",".join(ids[i:i+40]) + ")",
        }).json())
    if records:
        result = sync(book, records, status_only=True)
        if result.get("waiting_for_installNimbusAutomation"):
            raise RuntimeError("SMS worksheet automation is not installed")
        return result


def fill_site_numbers(sheet, cards, column, *, dry_run=False):
    rows = sheet.get(f"A:{column}", value_render_option="FORMULA")
    pos = ord(column) - ord("A")
    if not rows or len(rows[0]) <= pos or rows[0][pos].strip() != "מספר אתר" or rows[0][4].strip() != "מס הזמנה נימבוס":
        raise RuntimeError("Unexpected order or site column")
    lookup = {}
    for card in cards:
        key = studio.order_key(card["order_number"])
        lookup[key] = card if key not in lookup else None
    updates = []
    for i, row in enumerate(rows[1:], 2):
        if len(row) < 5 or (len(row) > pos and str(row[pos]).strip()):
            continue
        card = lookup.get(studio.order_key(row[4]))
        if not card or not card.get("site_number"):
            continue
        if str(row[3] or "").strip() and str(row[3]).strip() != studio.export_project_number(card):
            continue
        updates.append({"range": f"{column}{i}", "values": [[str(card["site_number"])]]})
    if updates and not dry_run:
        sheet.batch_update(updates, value_input_option="RAW")
    return len(updates)

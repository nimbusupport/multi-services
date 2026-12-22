"""Read-only view of the cancellation ledger. One nonempty row is one cancellation."""
from collections import defaultdict
from datetime import datetime, timedelta

from gspread.exceptions import WorksheetNotFound

from services.nimbus_sms_sheet import AGENTS, AGENT_HEADERS, CANCEL
from services.nimbus_recording_sync import order_key


def cancellation_time(value, display):
    if isinstance(value, (float, int)) and 1 <= value < 100000:
        return datetime(1899, 12, 30) + timedelta(seconds=round(value * 86400))
    for pattern in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%d.%m.%Y",
                    "%Y-%m-%d", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(display, pattern)
        except ValueError:
            continue
    return None


def build_report(values, dates, agents):
    if not values or len(values[0]) < 13 or [values[0][i].strip() for i in (3, 5, 7)] != [
        "מס הזמנה נימבוס", "מקור גיליון", "תאריך ביטול"
    ]:
        raise ValueError("Unexpected cancellations headers")
    headers = [v.strip() for v in values[0][:14]]
    if len(headers) == 13:
        headers.append('מת"ל')
    if headers[13] not in ('מת"ל', 'מת״ל', 'מתל'):
        raise ValueError("Unexpected sales agent column")
    lookup = defaultdict(list)
    if agents and agents[0] == AGENT_HEADERS:
        for entry in agents[1:]:
            if len(entry) == 3 and order_key(entry[0]) and entry[1].strip():
                lookup[order_key(entry[0]), entry[1].strip()].append(entry)
    rows = []
    for i, cells in enumerate(values[1:]):
        row = [str(v).strip() for v in cells[:14]] + [""] * (14 - len(cells))
        if not any(row[:8]):
            continue
        raw = dates[i][0] if i < len(dates) and dates[i] else None
        when = cancellation_time(raw, row[7])
        if when:
            row[7] = when.strftime("%d/%m/%Y %H:%M")
        if not row[13] and row[2] and order_key(row[3]):
            matches = [a for a in lookup[order_key(row[3]), row[2]]
                       if not row[3].upper().startswith("ORD-") or a[0] == row[3].upper()]
            if len(matches) == 1:
                row[13] = matches[0][2].strip()
        feature = " ".join(row[5].split())
        if feature == "- אולפן":
            feature = "הקלטת פתיח - אולפן"
        rows.append(dict(date=when.isoformat() if when else "", cells=row, feature=feature))
    rows.sort(key=lambda r: r["date"], reverse=True)
    return dict(headers=headers, rows=rows)


def load_report(book):
    sheet = book.worksheet(CANCEL)
    # The workbook uses US display dates. Serial values keep day/month unambiguous.
    values = sheet.get("A:N")
    dates = sheet.get("H2:H", value_render_option="UNFORMATTED_VALUE")
    try:
        agents = book.worksheet(AGENTS).get("A:C")
    except WorksheetNotFound:
        agents = []
    return build_report(values, dates, agents)

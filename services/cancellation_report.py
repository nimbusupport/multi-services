"""Read-only view of the cancellation ledger. One nonempty row is one cancellation."""
import re
from collections import defaultdict
from datetime import datetime, timedelta
from io import BytesIO

from gspread.exceptions import WorksheetNotFound

from services.nimbus_sms_sheet import AGENTS, AGENT_HEADERS, CANCEL
from services.nimbus_recording_sync import order_key


AGENT_ALIASES = {
    "avi.josef@hot.net.il": "אבי יוסף",
    "nir.cohen@hot.net.i": "ניר כהן",
    "nir.cohen@hot.net.il": "ניר כהן",
    "כהן,ניר": "ניר כהן",
    "ariel.vashdi@hot.net.il": "אריאל ושדי",
    "elyasaf.kimhi@hot.net.il": "אליאסף קמחי",
    "hezi.sharabi@hot.net.il": "שרעבי חזי",
    "khouri.imtanes@hot.net.il": "חורי מטאנס",
    "nisim.abo.sheh@hot.net.il": "ניסים אבו שאח",
    "בוקובזה,פרדי רז": "רז בוקובזה",
    "raz.bokobza@hot.net.il": "רז בוקובזה"
}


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


def clean_agent(value):
    value = str(value or "").strip()
    key = re.sub(r"\s*,\s*", ",", value.casefold())
    if key in AGENT_ALIASES:
        return AGENT_ALIASES[key]
    if re.fullmatch(r"[^@\s=,;]+@[^@\s,;]+\.[^@\s,;]+", value):
        return value
    if value.startswith(("=", "#")) or "@" in value or any(c.isdigit() for c in value):
        return ""
    return value if any(c.isalpha() for c in value) else ""


def build_report(values, dates, agents):
    if not values or len(values[0]) < 13 or [values[0][i].strip() for i in (3, 5, 7)] != [
        "מס הזמנה נימבוס", "מקור גיליון", "תאריך ביטול"
    ]:
        raise ValueError("Unexpected cancellations headers")
    headers = [v.strip() for v in values[0][:14]]
    headers[11] = "הערות"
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
        row[13] = clean_agent(row[13])
        if (not row[13] or "@" in row[13]) and row[2] and order_key(row[3]):
            matches = [a for a in lookup[order_key(row[3]), row[2]]
                       if not row[3].upper().startswith("ORD-") or a[0] == row[3].upper()]
            if len(matches) == 1:
                agent = clean_agent(matches[0][2])
                if agent and ("@" not in agent or not row[13]):
                    row[13] = agent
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


def report_excel(report, month):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = CANCEL
    sheet.sheet_view.rightToLeft = True
    sheet.freeze_panes = "A2"
    for col, width in enumerate((32, 16, 20, 24, 20, 25, 34, 22, 18, 24, 24, 50, 16, 35), 1):
        sheet.column_dimensions[get_column_letter(col)].width = width

    def append(index, values):
        for col, value in enumerate(values, 1):
            cell = sheet.cell(row=index, column=col, value=value)
            cell.data_type = "s"
            if cell.row == 1:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="153964")
            elif cell.column == 12:
                cell.alignment = Alignment(wrap_text=True)

    append(1, report["headers"])
    index = 1
    for row in report["rows"]:
        if row["date"].startswith(month):
            index += 1
            append(index, row["cells"])
    if sheet.max_row == 1:
        raise ValueError("No cancellations for this period")
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    book.save(output)
    return output.getvalue()

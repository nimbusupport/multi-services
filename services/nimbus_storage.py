"""Recorded extensions and storage use separate sheets but one work queue."""
from collections import defaultdict
import re

from services import nimbus_features as features, nimbus_forms as forms
from services.nimbus_bot_sync import mobile_number
from services.nimbus_export_details import INACTIVE, ProjectIndex
from services.nimbus_recording_sync import export_order_date, export_project_number, order_key


SHEETS = {"storage": "איחסון הקלטות", "call_recording": "שלוחות מוקלטות"}
SIZES = {"HOT-000053": 50, "HOT-000052": 100, "HOT-000051": 200}
CANCELLED = {"בוטל", "לא מעוניין"}
DONE = "בוצע"


def size_key(value):
    match = re.search(r"(?<!\d)(50|100|200)(?!\d)", str(value))
    return int(match[1]) if match else None


def queue(rows, service):
    for index, row in enumerate(rows[1:], 2):
        if len(row) < 5 or not row[0].strip() or not row[4].strip():
            continue
        status = row[7].strip() if len(row) > 7 else ""
        if status in CANCELLED or status == DONE:
            continue
        detail = row[9].strip() if len(row) > 9 else ""
        yield dict(row=index, service=service, name=row[0].strip(), order_id=row[4].strip(),
                   project=row[3].strip(), detail=detail, status=status or "ממתין",
                   storage_size=detail or "בלי נפח",
                   domain=row[13].strip() if service == "call_recording" and len(row) > 13 else "")


def sync(book, snapshots, *, dry_run=False, request=None):
    snapshots = list(snapshots)
    projects = ProjectIndex(s["card"] for s in snapshots)
    candidates = defaultdict(list)
    for snapshot in snapshots:
        card = snapshot["card"]
        key = order_key(card.get("order_number"))
        if not key or card.get("status") in INACTIVE or card.get("status") == "awaiting_customer_signature":
            continue
        for service in SHEETS:
            items = [(k, item) for k, item in features.feature_items(card.get("features"))
                     if forms.sku_key(item) in features.SERVICES[service]]
            if items:
                candidates[service, key].append((snapshot, items))
    counts = dict.fromkeys(SHEETS, 0)
    if not candidates:
        return counts
    ledger = book.worksheet("ביטולים").get("C:F")
    if not ledger or ledger[0][1:4] != ["מס הזמנה נימבוס", "סטטוס", "מקור גיליון"]:
        raise RuntimeError("Unexpected cancellation columns")
    cancelled = {(r[3].strip(), order_key(r[1]), r[0].strip()) for r in ledger[1:] if len(r) >= 4}
    receipts = []
    for service, title in SHEETS.items():
        sheet = book.worksheet(title)
        rows = sheet.get("A:R")
        agent = 12 if service == "storage" else 11
        headers = {4: "מס הזמנה נימבוס", 7: "סטטוס", 8: "תאריך ביצוע", agent: "מייל מתל",
                   9: "נפח איחסון הקלטות" if service == "storage" else "מס שלוחות", 17: "מספר אתר"}
        if not rows or any(len(rows[0]) <= i or rows[0][i].strip() != h for i, h in headers.items()):
            raise RuntimeError(f"Unexpected columns in {title}")
        existing = defaultdict(list)
        for row in rows[1:]:
            if len(row) >= 5:
                existing[order_key(row[4])].append(row)
        additions = []
        for (kind, key), matches in candidates.items():
            if kind != service or len(matches) != 1:
                continue
            snapshot, items = matches[0]
            card = projects.for_export(snapshot["card"])
            project = export_project_number(card)
            if not project or (title, key, project) in cancelled or (title, key, "") in cancelled:
                continue
            confirmed = {r["feature_key"] for r in snapshot.get("receipts") or []}
            groups = defaultdict(list)
            for feature_key, item in items:
                groups[SIZES.get(forms.sku_key(item))].append((feature_key, item))
            for size, group in groups.items():
                pending = [k for k, _ in group if k not in confirmed]
                if not pending:
                    continue
                previous = [r for r in existing[key] if (not r[3].strip() or r[3].strip() == project)
                            and (not r[4].upper().startswith("ORD-") or r[4].upper() == card["order_number"])]
                if size:
                    previous = [r for r in previous if len(r) <= 9 or size_key(r[9]) in (None, size)]
                if previous:
                    if len(previous) == 1 and len(previous[0]) > 7 and previous[0][7].strip() == DONE:
                        receipts.extend(dict(order_id=snapshot["order_id"], feature_key=k) for k in pending)
                    continue
                detail = f"{size} גיגה" if size else str(sum(int(item.get("quantity") or 1) for _, item in group))
                row = [card.get("business_name"), card.get("business_id"),
                       mobile_number(card.get("phone")) or mobile_number(card.get("branch_phone")),
                       project, card["order_number"].split("-")[-1], (card.get("project_manager") or {}).get("name"),
                       export_order_date(card), "", "", detail] + [""] * 8
                row[agent] = (card.get("sales_agent") or {}).get("email")
                row[17] = card.get("site_number")
                additions.append([str(v or "").strip() for v in row])
        counts[service] = len(additions)
        if additions and not dry_run:
            start = len(rows) + 1
            end = len(rows) + len(additions)
            if end > sheet.row_count:
                sheet.add_rows(end - sheet.row_count)
            target = f"A{start}:R{end}"
            if any(any(cell != "" for cell in row) for row in sheet.get(target, value_render_option="FORMULA")):
                raise RuntimeError("Recording rows changed during export")
            sheet.update(range_name=target, values=additions, raw=True)
    if request and receipts and not dry_run:
        features.mark_service(request, receipts)
    return counts

"""Export Mail to Fax orders and reconcile completed sheet rows with Nimbus."""
from collections import defaultdict
from datetime import datetime
import re

from services import nimbus_features as features, nimbus_forms as forms, nimbus_order_inbox as inbox
from services.nimbus_recording_sync import ISRAEL, export_project_number, order_key
from services.nimbus_export_details import ProjectIndex

SHEET = "m2f / f2m"
SKU = "HOT-000048"
PENDING = "בתהליך"
DONE = "בוצע"
HEADERS = {0: "שם לקוח", 4: "מס הזמנה נימבוס", 7: "סטטוס", 8: "תאריך ביצוע",
           9: "כתובת מייל לשירות", 12: "מייל מתל", 16: "תאריך שינוי סטטוס",
           17: "מספר אתר", 18: "דומיין"}


def snapshots(request):
    after = 0
    while True:
        rows = request("GET", inbox.TABLE, params={
            "select": f"id,order_id,card,customer_domain,receipts:{features.STATUS}(feature_key)",
            "id": f"gt.{after}", "order": "id.asc", "limit": 100,
        }).json()
        yield from rows
        if len(rows) < 100:
            return
        after = rows[-1]["id"]


def valid_email(value):
    return bool(re.fullmatch(r"[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+", value))


def domain_value(value):
    text = str(value or "").strip()
    return "" if text.lower() in {"accepted", "missing", "-", "#n/a", "#ref!"} else text


def export_rows(snapshot, now, projects=None):
    card = snapshot["card"]
    number = card["order_number"]
    if "mail_to_fax_emails" not in card:
        # Older snapshots omitted the service configuration and site number.
        latest = forms.get_customer_card(number)
        if not latest or not any(forms.sku_key(i) == SKU for i in latest["items"]):
            raise RuntimeError("Cannot verify Mail to Fax configuration for " + number)
        card = {**card, **latest, **{k: card[k] for k in ("project_number", "site_number", "project_manager")
                                    if card.get(k) and not latest.get(k)}}
    if projects:
        card = projects.for_export(card)
    if not export_project_number(card):
        return
    emails = card.get("mail_to_fax_emails") or [str(card.get("business_email") or "").strip()]
    domain = domain_value(inbox.with_customer_domain(card, snapshot).get("domain_number"))
    created = datetime.fromisoformat(card["created_at"].replace("Z", "+00:00"))
    if created.tzinfo:
        created = created.astimezone(ISRAEL)
    phone = card.get("phone") or card.get("branch_phone")
    digits = forms.whatsapp_number(phone)
    if digits and digits.startswith("972"):
        phone = "0" + digits[3:]
    base = [
        card.get("business_name"), card.get("business_id"), phone,
        export_project_number(card), number.rsplit("-", 1)[-1], (card.get("project_manager") or {}).get("name"),
        created.strftime("%d/%m/%Y %H:%M"), PENDING,
    ]
    for email in dict.fromkeys(emails):
        row = base + ["", email if valid_email(email) else "", "", "", (card.get("sales_agent") or {}).get("email"),
                      "", "", "", now.strftime("%m/%d/%Y"), card.get("site_number"), domain]
        yield [str(value or "").strip() for value in row]


def sync(book, orders, *, dry_run=False, request=None):
    orders = list(orders)
    projects = ProjectIndex(order["card"] for order in orders)
    candidates = defaultdict(list)
    for order in orders:
        card = order["card"]
        key = order_key(card.get("order_number"))
        if key and any(forms.sku_key(i) == SKU for i in card.get("items") or []):
            candidates[key].append(order)
    if not candidates:
        return 0
    sheet = book.worksheet(SHEET)
    rows = sheet.get("A:S", value_render_option="FORMULA")
    if not rows or any(len(rows[0]) <= i or rows[0][i].strip() != title for i, title in HEADERS.items()):
        raise RuntimeError("Unexpected F2M worksheet headers")
    cancelled = book.worksheet("ביטולים").get("D:F")
    if not cancelled or cancelled[0][:3] != ["מס הזמנה נימבוס", "סטטוס", "מקור גיליון"]:
        raise RuntimeError("Unexpected cancellations worksheet headers")
    excluded = {order_key(r[0]) for r in cancelled[1:] if len(r) >= 3 and r[2].strip() == SHEET}
    existing = defaultdict(list)
    for row in rows[1:]:
        if len(row) >= 5:
            existing[order_key(row[4])].append(row)
    additions, receipts = [], []
    now = datetime.now(ISRAEL)
    for key, matches in candidates.items():
        if key in excluded or len(matches) != 1:
            continue
        order = matches[0]
        card = order["card"]
        done = {r["feature_key"] for r in order.get("receipts") or []}
        pending = [k for k, item in features.feature_items(card.get("features"))
                   if forms.sku_key(item) == SKU and k not in done]
        if not pending:
            continue
        if key in existing:
            if all(len(r) >= 8 and r[7].strip() == DONE and
                   (not r[3] or r[3].strip() == export_project_number(card)) for r in existing[key]):
                receipts.extend({"order_id": order["order_id"], "feature_key": k} for k in pending)
            continue
        if not export_project_number(projects.for_export(card)) or card.get("status") in {"cancelled", "canceled", "draft", "price_offer"}:
            continue
        additions.extend(export_rows(order, now, projects))
    if not dry_run:
        if additions:
            end = len(rows) + len(additions)
            if end > sheet.row_count:
                sheet.add_rows(end - sheet.row_count)
            target = f"A{len(rows) + 1}:S{end}"
            if any(any(row) for row in sheet.get(target, value_render_option="FORMULA")):
                raise RuntimeError("F2M rows changed during export. Retry sync.")
            sheet.update(range_name=target, values=additions, raw=True)
        if request and receipts:
            features.mark_service(request, receipts)
    return len(additions)

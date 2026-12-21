"""Completed SMS allocations, with one row per domain and NumberCGRT pair."""
from datetime import datetime, time, timezone

from services import nimbus_features, nimbus_order_inbox
from services.nimbus_recording_sync import ISRAEL
from services.nimbus_reports import number_key


ALLOCATIONS = "sms_allocations"


def save_confirmation(request, customer, domain, number, did):
    sheet = bool(customer.get("sheet_row"))
    request("POST", ALLOCATIONS, prefer="resolution=merge-duplicates", json_body={
        "source": "sheet" if sheet else "manual", "domain": domain, "numbercgr": number,
        "did": did, "confirmed_at": datetime.now(timezone.utc).isoformat(),
        "customer_name": customer.get("name") if sheet else None,
        "order_number": str(customer.get("order_number") or "") if sheet else None,
    })


def confirmed_dids(request):
    """Only provisioned numbers count. Status-only completions have no NumberCGRT."""
    for table, order in ((nimbus_features.STATUS, "order_id,feature_key"),
                         (ALLOCATIONS, "domain,numbercgr")):
        offset = 0
        while True:
            rows = request("GET", table, params={
                "select": "did", "did": "not.is.null", "numbercgr": "not.is.null",
                "order": order, "limit": 500, "offset": offset,
            }).json()
            for row in rows:
                yield row["did"]
            if len(rows) < 500:
                break
            offset += len(rows)


def saved_rows(request, table):
    offset = 0
    nimbus = table == nimbus_features.STATUS
    params = {
        "select": "domain,numbercgr,did,confirmed_at,order:" + nimbus_order_inbox.TABLE
                  + "(order_number,business_name:card->>business_name)",
        "numbercgr": "not.is.null", "domain": "not.is.null",
        "order": "confirmed_at.desc,order_id,feature_key",
    } if nimbus else {"select": "domain,numbercgr,did,confirmed_at,source,customer_name,order_number",
                      "order": "confirmed_at.desc,domain,numbercgr"}
    while True:
        rows = request("GET", table, params={**params, "limit": 500, "offset": offset}).json()
        for row in rows:
            if nimbus:
                order = row.get("order") or {}
                yield {**row, "name": order.get("business_name"), "order_number": order.get("order_number"),
                       "source": "Nimbus 360"}
            else:
                yield {**row, "name": row.get("customer_name"),
                       "source": "הזנה ידנית" if row["source"] == "manual" else "הזמנה מהגיליון"}
        if len(rows) < 500:
            return
        offset += len(rows)


def combine(records, sheet_rows, domain, parse_date, is_marked, sheet_name):
    selected = {}
    search = domain.strip().casefold()

    def add(row, stamp, priority):
        label = str(row.get("domain") or "").strip()
        number = str(row.get("numbercgr") or "").strip()
        key = (label.casefold(), number_key(number))
        if not label or not key[1] or (search and key[0] != search):
            return
        # The sheet may have been marked days after provisioning.
        sort_time = stamp.timestamp() if stamp else float("-inf")
        if key in selected and selected[key][:2] >= (priority, sort_time):
            return
        selected[key] = (priority, sort_time, {
            "domain": label, "numbercgr": number, "did": row.get("did") or "",
            "name": row.get("name") or "", "order_number": row.get("order_number") or "",
            "date": stamp.strftime("%d/%m/%Y %H:%M" if priority else "%d/%m/%Y") if stamp else "",
            "sheet": row["source"],
        })

    for row in records:
        stamp = datetime.fromisoformat(row["confirmed_at"].replace("Z", "+00:00")).astimezone(ISRAEL)
        add(row, stamp, 1)
    for row in sheet_rows:
        # C:F = domain, usage date, used checkbox, formatted NumberCGRT.
        if len(row) < 4 or not is_marked(row[2]):
            continue
        day = parse_date(row[1], "mdy")
        stamp = datetime.combine(day, time.min, tzinfo=ISRAEL) if day else None
        add({"domain": row[0], "numbercgr": row[3], "source": sheet_name}, stamp, 0)
    return [item[2] for item in sorted(selected.values(), key=lambda item: item[1], reverse=True)]

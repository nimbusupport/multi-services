"""Initial SMS export, including sites for older snapshots with unchanged revision."""
import argparse
from datetime import datetime

from scripts.sync_nimbus_orders import read_page
from services import nimbus_sms_sheet as sms


def restore_sites(rows, now):
    missing = {row["order_id"]: row["card"] for row in rows
               if not row["card"].get("site_number")
               and (values := sms.order_row(row, now))
               and values[6][3:] == now.strftime("%m/%Y")}
    if not missing:
        return
    sites = {}
    cursor = "0"
    while True:
        records, cursor, more = read_page(cursor)
        for record in records:
            uid = record["order_id"]
            if uid in missing:
                if record.get("event") == "removed":
                    sites.pop(uid, None)
                else:
                    sites[uid] = (record["payload"].get("order") or {}).get("site_number")
        if not more:
            break
    for uid, site in sites.items():
        if site:
            missing[uid]["site_number"] = site


if __name__ == "__main__":
    from app import get_gspread_client, SPREADSHEET_ID, _supabase_request
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    book = get_gspread_client().open_by_key(SPREADSHEET_ID)
    now = datetime.now(sms.studio.ISRAEL)
    rows = sms.snapshots(_supabase_request)
    restore_sites(rows, now)
    print("Current month orders without site:", sum(
        1 for row in rows if (v := sms.order_row(row, now)) and v[6][3:] == now.strftime("%m/%Y") and not v[14]))
    result = sms.sync(book, rows, now=now, dry_run=args.dry_run, refresh_agents=True)
    print(result)
    if "waiting_for_installNimbusAutomation" in result:
        raise SystemExit("Run installNimbusAutomation in Apps Script first.")

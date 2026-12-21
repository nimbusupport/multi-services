"""Replay Forms snapshots into Nimbus. Run python -m scripts.sync_nimbus_orders."""
import argparse
import time

import requests

from services import nimbus_forms as forms, nimbus_order_inbox as inbox


def read_page(cursor):
    for attempt in range(6):
        try:
            return forms.load_change_page(cursor)
        except forms.FormsRateLimitError as exc:
            delay = int(exc.retry_after) if exc.retry_after.isdecimal() else 60
        except (requests.Timeout, requests.ConnectionError):
            delay = 2 ** attempt
        if attempt == 5:
            raise RuntimeError(f"Forms unavailable at cursor {cursor}")
        time.sleep(max(1, delay))


def revisions(request):
    cursor = "0"
    result = {}
    while cursor is not None:
        rows, cursor = inbox.page(request, cursor, limit=500, select="id,order_id,revision")
        result.update((row["order_id"], row["revision"]) for row in rows)
    return result


def sync(request, after="0"):
    before = revisions(request)
    latest = {}
    unnumbered = set()
    while True:
        records, after, more = read_page(after)
        numbered = []
        for record in records:
            order = record["payload"].get("order") or {}
            if order.get("order_number") or record.get("order_number"):
                numbered.append(record)
            else:
                unnumbered.add(record["order_id"])
        if numbered:
            for snapshot in inbox.prepare_batch({"records": numbered}):
                key = snapshot["order_id"]
                if key not in latest or snapshot["revision"] > latest[key]["revision"]:
                    latest[key] = snapshot
        print(f"Cursor {after}, unique orders {len(latest)}", flush=True)
        if not more:
            break

    # The database also checks revisions atomically against concurrent Forms deliveries.
    changed = [row for key, row in latest.items() if row["revision"] > before.get(key, -1)]
    applied = 0
    for i in range(0, len(changed), inbox.MAX_BATCH_SIZE):
        applied += inbox.save(request, changed[i:i + inbox.MAX_BATCH_SIZE])
    saved = revisions(request)
    missing = sum(saved.get(key, -1) < row["revision"] for key, row in latest.items())
    if missing:
        raise RuntimeError(f"{missing} missing or outdated orders after sync")
    return dict(scanned=len(latest), new=len(latest.keys() - before.keys()),
                applied=applied, total=len(saved), cursor=after,
                unnumbered=len(unnumbered - latest.keys()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after", default="0", help="Cursor from a successful earlier run")
    args = parser.parse_args()
    if not forms.CHANGE_CURSOR.fullmatch(args.after):
        parser.error("Invalid change cursor")
    from app import _supabase_request

    print(sync(_supabase_request, args.after))

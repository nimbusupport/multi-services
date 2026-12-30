"""Replay Forms snapshots into Nimbus. Run python -m scripts.sync_nimbus_orders."""
import argparse
from contextlib import contextmanager
import time
from datetime import datetime
from pathlib import Path

import requests

from services import nimbus_forms as forms, nimbus_order_inbox as inbox


def read_page(cursor):
    for attempt in range(6):
        try:
            return forms.load_change_page(cursor, allow_removed=True)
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


def sync_feature_sheets(request, *, dry_run=False, preview=()):
    from app import (BOT_SHEET_NAME, HUMAN_SERVICE_SHEET_NAME, RECORDING_OPENING_SHEET_NAME,
                     SPREADSHEET_ID, get_gspread_client)
    from services import nimbus_bot_sync as answering, nimbus_recording_sync as studio, nimbus_sms_sheet, nimbus_f2m, nimbus_storage

    # Recheck all orders even after an interrupted export or a late project assignment.
    snapshots = {row["order_id"]: row for row in nimbus_sms_sheet.snapshots(request)}
    if dry_run:
        for row in preview:
            key = row["order_id"]
            snapshots[key] = {**snapshots.get(key, {}), **row}
    orders = [row["card"] for row in snapshots.values()]
    book = get_gspread_client().open_by_key(SPREADSHEET_ID)
    counts = {}
    for label, name in (("studio", RECORDING_OPENING_SHEET_NAME), ("bot", BOT_SHEET_NAME),
                        ("human", HUMAN_SERVICE_SHEET_NAME)):
        print(f"Checking {label}...", flush=True)
        sheet = book.worksheet(name)
        if label == "studio":
            counts[label] = studio.append_missing(
                book, sheet, studio.recording_candidates(orders), studio.branch_index(orders), dry_run=dry_run)
        else:
            human = label == "human"
            skus = answering.HUMAN_SKUS if human else answering.BOT_SKUS
            counts[label] = answering.append_missing(
                book, sheet, answering.service_orders(orders, skus), human=human, dry_run=dry_run)
        action = "pending" if dry_run else "added"
        print(f"{label} {action}: {counts[label]}", flush=True)
    counts["f2m"] = nimbus_f2m.sync(book, snapshots.values(), dry_run=dry_run, request=request)
    print(f"F2M {action}: {counts['f2m']}", flush=True)
    counts.update(nimbus_storage.sync(book, snapshots.values(), dry_run=dry_run, request=request))
    for service in nimbus_storage.SHEETS:
        print(f"{service} {action}: {counts[service]}", flush=True)
    counts["sms"] = nimbus_sms_sheet.sync(book, list(snapshots.values()), dry_run=dry_run, refresh_agents=True)
    print(f"SMS {action}: {counts['sms']}", flush=True)
    return counts


def sync(request, after="0", *, dry_run=False, with_sheets=False):
    before = revisions(request)
    latest = {}
    unnumbered = set()
    while True:
        records, after, more = read_page(after)
        numbered = []
        for record in records:
            if record.get("event") == "removed":
                # A removal must never delete a Nimbus card or replay an earlier snapshot.
                numbered = [r for r in numbered if r["order_id"] != record["order_id"]]
                latest.pop(record["order_id"], None)
                continue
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
    if dry_run:
        result = dict(dry_run=True, scanned=len(latest), pending=len(changed), cursor=after)
        if with_sheets:
            result["sheets_pending"] = sync_feature_sheets(request, dry_run=True, preview=changed)
        return result
    applied = 0
    for i in range(0, len(changed), inbox.MAX_BATCH_SIZE):
        applied += inbox.save(request, changed[i:i + inbox.MAX_BATCH_SIZE])
    saved = revisions(request)
    missing = sum(saved.get(key, -1) < row["revision"] for key, row in latest.items())
    if missing:
        raise RuntimeError(f"{missing} missing or outdated orders after sync")
    result = dict(scanned=len(latest), new=len(latest.keys() - before.keys()),
                  applied=applied, total=len(saved), cursor=after,
                  unnumbered=len(unnumbered - latest.keys()))
    if with_sheets:
        result["sheets_added"] = sync_feature_sheets(request)
    return result


@contextmanager
def run_lock(path):
    # The OS releases the lock even if a Windows console is closed mid-run.
    import os
    with path.open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Cannot lock sync. Check for another running instance.") from exc
        yield


def scheduled(request, directory, *, dry_run=False, with_sheets=False):
    directory.mkdir(parents=True, exist_ok=True)
    checkpoint = directory / "nimbus_cursor.txt"
    log = directory / "nimbus_sync.log"

    def write_log(message):
        with log.open("a", encoding="utf-8") as output:
            print(datetime.now().isoformat(timespec="seconds"), message, file=output)

    try:
        after = checkpoint.read_text(encoding="ascii").strip() if checkpoint.exists() else "0"
        if not forms.CHANGE_CURSOR.fullmatch(after):
            raise ValueError("Invalid saved cursor")
        result = sync(request, after, dry_run=dry_run, with_sheets=with_sheets)
        if not dry_run:
            temporary = checkpoint.with_suffix(".tmp")
            temporary.write_text(result["cursor"], encoding="ascii")
            temporary.replace(checkpoint)
        write_log(f"OK {result}")
        return result
    except Exception as exc:
        write_log(f"ERROR {type(exc).__name__}")
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after", default="0", help="Cursor from a successful earlier run")
    parser.add_argument("--scheduled", action="store_true", help="Resume from the last verified local cursor")
    parser.add_argument("--dry-run", action="store_true", help="Read only, without advancing the cursor")
    parser.add_argument("--with-sheets", action="store_true", help="Also export studio, bot and human orders")
    args = parser.parse_args()
    if args.with_sheets and not args.scheduled:
        parser.error("--with-sheets requires --scheduled")
    if args.scheduled and args.after != "0":
        parser.error("Use --after only for manual runs")
    if not forms.CHANGE_CURSOR.fullmatch(args.after):
        parser.error("Invalid change cursor")
    from app import _supabase_request

    if args.scheduled:
        directory = Path(__file__).resolve().parents[1] / "log"
        directory.mkdir(parents=True, exist_ok=True)
        with run_lock(directory / "nimbus_sync.lock"):
            print(scheduled(_supabase_request, directory, dry_run=args.dry_run, with_sheets=args.with_sheets))
    else:
        print(sync(_supabase_request, args.after, dry_run=args.dry_run))

import os
from uuid import UUID

from services import nimbus_forms


TABLE = "nimbus_360_order_snapshots"
MAX_BATCH_SIZE = 50
SUMMARY_FIELDS = (
    "order_number", "business_name", "address", "domain_number", "created_at",
    "scheduled_date", "status", "technician_name", "phone",
)


def enabled():
    return os.getenv("VERCEL") == "1" or os.getenv("NIMBUS_360_ORDER_SOURCE", "").strip().lower() != "pull"


def prepare_batch(body):
    if not isinstance(body, dict):
        raise ValueError("Expected a JSON object")
    records = body.get("records", [body])
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_BATCH_SIZE:
        raise ValueError("Expected 1 to 50 order snapshots")

    snapshots = {}
    for record in records:
        if not isinstance(record, dict) or record.get("event", "snapshot") != "snapshot":
            raise ValueError("Expected an order snapshot")
        revision = record.get("revision")
        if type(revision) is not int or not 0 <= revision <= 2**63 - 1:
            raise ValueError("An integer revision is required")
        try:
            card = nimbus_forms.customer_card_from_record(record)
            order = record["payload"].get("order") or {}
            order_id = str(UUID(record.get("order_id") or order.get("order_id") or ""))
            if order.get("order_id") and str(UUID(order["order_id"])) != order_id:
                raise ValueError("Order IDs must match")
        except (AttributeError, TypeError, ValueError, nimbus_forms.FormsResponseError) as exc:
            raise ValueError("Invalid order snapshot") from exc

        previous = snapshots.get(order_id)
        if previous is None or revision > previous["revision"]:
            snapshots[order_id] = {
                "order_id": order_id,
                "order_number": card["order_number"],
                "revision": revision,
                "card": card,
            }
    return list(snapshots.values())


def save(request, snapshots):
    return request(
        "POST", "rpc/nimbus_360_store_order_snapshots", json_body={"snapshots": snapshots},
    ).json()


def summary(row):
    return {**{key: row["card"].get(key) for key in SUMMARY_FIELDS}, "order_id": row["order_id"]}


def page(request, after="0", *, limit=nimbus_forms.PAGE_SIZE):
    rows = request("GET", TABLE, params={
        "select": "id,order_id,card",
        "id": f"gt.{after}",
        "order": "id.asc",
        "limit": limit + 1,
    }).json()
    return rows[:limit], str(rows[limit - 1]["id"]) if len(rows) > limit else None


def find(request, query, *, single=False):
    field = "order_number" if nimbus_forms.ORDER_NUMBER.fullmatch(query) else "order_suffix"
    rows = request("GET", TABLE, params={
        "select": "order_id,card",
        field: f"eq.{query}",
        "order": "id.desc",
        **({"limit": 1} if single else {}),
    }).json()
    if single:
        return rows[0]["card"] if rows else None
    return [summary(row) for row in rows]

# Nimbus 360 order webhook

Forms can send an order snapshot to `POST /api/nimbus-360/forms/orders` with the headers below.

```http
Authorization: Bearer <NIMBUS_360_PUSH_TOKEN>
Content-Type: application/json
```

Use the same snapshot structure as the Forms changes feed. Send each order after creation or update, with its UUID, a monotonically increasing numeric revision, and its complete payload. The endpoint also accepts `{"records": [...]}` for backfill, with up to 50 snapshots and 2 MiB total per request.

```json
{
  "event": "snapshot",
  "order_id": "00000000-0000-4000-8000-000000000001",
  "revision": 1,
  "payload": {
    "order": {"order_number": "ORD-2026-00001", "status": "new"},
    "customer": {"business_name": "Example", "business_id": "001234567"},
    "lifecycle": {"order": {"status": "scheduled"}},
    "sales_agent": {"name": "Agent", "email": "agent@example.com", "phone": "0500000000"},
    "project_manager": {"name": "Manager", "email": "manager@example.com", "phone": "0500000001"},
    "branch": {},
    "telephony": {},
    "installations": [],
    "order_items": [],
    "purchased_products": [],
    "service_requirements": {"configured_units": []}
  }
}
```

The response contains `received` (unique order IDs in the batch) and `applied` (new orders or newer revisions). Retrying a recorded revision succeeds with `applied: 0`. Retry `503` responses after a delay. The database stores the fields used by the customer card, searches, and studio export.

The snapshot's `card` JSONB contains `business_id`, `status`, `sales_agent`, and `project_manager`. Send IDs and phone numbers as strings to preserve leading zeros. The list and card use `lifecycle.order.status` whenever present, including an empty string. Only the detail card receives staff contact information.

## Production setup

1. Provision the Nimbus-only table and function with [the Supabase SQL file](supabase_nimbus_360_orders.sql). The application's Supabase connection needs a server-side service-role credential.
2. Set `NIMBUS_360_PUSH_TOKEN` in the Vercel production environment as a secret, deploy, and give Forms the same value through your normal secret-sharing channel.
3. Configure Forms to send updates and backfill existing orders. Confirm the endpoint returns `200` and the expected applied count.

The Nimbus list, search, customer card, and studio exports read saved snapshots by default. Vercel always uses Supabase. For local diagnostics, set `NIMBUS_360_ORDER_SOURCE=pull` to query Forms directly.

## Recover missing deliveries

Run `python -m scripts.sync_nimbus_orders` from the repository root with the app's Forms and Supabase credentials. This reads the Forms changes feed from the beginning, keeps the highest revision per order and imports new or newer orders through the same database function as the webhook. It checks the stored revisions after writing. Existing domain overrides and feature receipts remain in place.

For an incremental run, pass `--after` with the cursor from the **final summary of a successful run**. Progress lines only indicate how far the reader has scanned. If a run fails, restart from the previous successful cursor or omit it for a full scan.

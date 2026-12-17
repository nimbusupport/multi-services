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
    "customer": {"business_name": "Example"},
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

## Production setup

1. Provision the Nimbus-only table and function with [the Supabase SQL file](supabase_nimbus_360_orders.sql). The application's Supabase connection needs a server-side service-role credential.
2. Set `NIMBUS_360_PUSH_TOKEN` in the Vercel production environment as a secret, deploy, and give Forms the same value through your normal secret-sharing channel.
3. Configure Forms to send updates and backfill existing orders. Confirm the endpoint returns `200` and the expected applied count.

The Nimbus list, search, customer card, and studio exports read saved snapshots by default. Vercel always uses Supabase. For local diagnostics, set `NIMBUS_360_ORDER_SOURCE=pull` to query Forms directly.

begin;

create table if not exists public.nimbus_360_order_snapshots (
    id bigint generated always as identity primary key,
    order_id uuid not null unique,
    order_number text not null check (order_number ~ '^ORD-[0-9]{4}-[0-9]{1,12}$'),
    order_suffix text generated always as (split_part(order_number, '-', 3)) stored,
    revision bigint not null check (revision >= 0),
    card jsonb not null check (jsonb_typeof(card) = 'object')
);

alter table public.nimbus_360_order_snapshots
    add column if not exists customer_domain text;

create index if not exists nimbus_360_order_number_idx
    on public.nimbus_360_order_snapshots (order_number);
create index if not exists nimbus_360_order_suffix_idx
    on public.nimbus_360_order_snapshots (order_suffix);

alter table public.nimbus_360_order_snapshots enable row level security;
revoke all on public.nimbus_360_order_snapshots from public, anon, authenticated;
grant select, insert, update on public.nimbus_360_order_snapshots to service_role;
grant usage on sequence public.nimbus_360_order_snapshots_id_seq to service_role;

create or replace function public.nimbus_360_store_order_snapshots(snapshots jsonb)
returns integer
language sql
security invoker
set search_path = ''
as $$
    with applied as (
        insert into public.nimbus_360_order_snapshots as current_snapshot (order_id, order_number, revision, card)
        select incoming.order_id, incoming.order_number, incoming.revision, incoming.card
        from jsonb_to_recordset(snapshots) as incoming(order_id uuid, order_number text, revision bigint, card jsonb)
        on conflict (order_id) do update set
            order_number = excluded.order_number,
            revision = excluded.revision,
            card = excluded.card
        where excluded.revision > current_snapshot.revision
        returning 1
    )
    select count(*)::integer from applied;
$$;

revoke execute on function public.nimbus_360_store_order_snapshots(jsonb) from public, anon, authenticated;
grant execute on function public.nimbus_360_store_order_snapshots(jsonb) to service_role;

commit;

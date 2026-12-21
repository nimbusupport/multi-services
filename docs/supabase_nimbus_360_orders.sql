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

create table if not exists public.nimbus_360_feature_status (
    order_id uuid not null references public.nimbus_360_order_snapshots(order_id) on delete cascade,
    feature_key text not null,
    confirmed_at timestamptz not null default now(),
    numbercgr text,
    domain text,
    did text,
    cgr_saved boolean not null default true,
    primary key (order_id, feature_key)
);
alter table public.nimbus_360_feature_status
    add column if not exists sms_text text,
    add column if not exists sms_item_id text,
    add column if not exists forms_pending boolean not null default false;
alter table public.nimbus_360_feature_status enable row level security;
revoke all on public.nimbus_360_feature_status from public, anon, authenticated;
grant select, insert, update on public.nimbus_360_feature_status to service_role;

create table if not exists public.nimbus_360_sms_drafts (
    draft_key text primary key,
    order_number text,
    customer_name text not null,
    created_at timestamptz not null default now()
);
alter table public.nimbus_360_sms_drafts enable row level security;
revoke all on public.nimbus_360_sms_drafts from public, anon, authenticated;
grant select, insert, delete on public.nimbus_360_sms_drafts to service_role;

-- Confirmed legacy and manual SMS allocations. Nimbus uses nimbus_360_feature_status.
create table if not exists public.sms_allocations (
    domain text not null check (btrim(domain) <> ''),
    numbercgr text not null check (btrim(numbercgr) <> ''),
    confirmed_at timestamptz not null default now(),
    source text not null check (source in ('sheet', 'manual')),
    customer_name text,
    order_number text,
    did text,
    primary key (domain, numbercgr)
);
alter table public.sms_allocations enable row level security;
revoke all on public.sms_allocations from public, anon, authenticated;
grant select, insert, update on public.sms_allocations to service_role;
create index if not exists sms_allocations_recent on public.sms_allocations (confirmed_at desc);

commit;

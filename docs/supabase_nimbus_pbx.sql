create table public.nimbus_pbx_devices (
  token_hash text primary key check (length(token_hash)=64),
  technician text not null,
  enabled boolean not null default true
);
create table public.nimbus_pbx_setups (
  order_number text primary key,
  domain text not null,
  created_at timestamptz not null,
  run_id text not null unique,
  encrypted_data text not null
);
alter table public.nimbus_pbx_devices enable row level security;
alter table public.nimbus_pbx_setups enable row level security;
revoke all on public.nimbus_pbx_devices, public.nimbus_pbx_setups from public, anon, authenticated, service_role;
grant select on public.nimbus_pbx_devices to service_role;
grant select,insert,update on public.nimbus_pbx_setups to service_role;

create function public.nimbus_store_pbx(p_order text, p_domain text, p_created timestamptz, p_run text, p_data text)
returns boolean language plpgsql security invoker set search_path='' as $$
declare
  snap public.nimbus_360_order_snapshots%rowtype;
begin
  select * into snap from public.nimbus_360_order_snapshots where order_number=p_order order by id desc limit 1 for update;
  if not found or lower(btrim(coalesce(snap.customer_domain,snap.card->>'domain_number',''))) not in ('','missing','accepted',lower(p_domain)) then
    return false;
  end if;
  insert into public.nimbus_pbx_setups as existing (order_number, domain, created_at, run_id, encrypted_data)
  values (p_order,p_domain,p_created,p_run,p_data)
  on conflict (order_number) do update set created_at=excluded.created_at,run_id=excluded.run_id,encrypted_data=excluded.encrypted_data
  where existing.domain=excluded.domain and existing.created_at<excluded.created_at and existing.run_id<>excluded.run_id;
  if not found then
    return exists(select 1 from public.nimbus_pbx_setups where order_number=p_order and run_id=p_run and domain=p_domain);
  end if;
  update public.nimbus_360_order_snapshots set customer_domain=p_domain where id=snap.id;
  return true;
end;
$$;
revoke all on function public.nimbus_store_pbx(text,text,timestamptz,text,text) from public, anon, authenticated;
grant execute on function public.nimbus_store_pbx(text,text,timestamptz,text,text) to service_role;

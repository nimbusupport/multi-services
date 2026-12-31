-- Keep order-specific corrections across Forms refreshes.
alter table public.nimbus_360_order_snapshots
    add column if not exists business_edits jsonb not null default '{}'::jsonb;

create or replace function public.nimbus_keep_business_edits()
returns trigger language plpgsql security invoker set search_path = '' as $$
begin
    if old.order_number <> new.order_number or
       btrim(old.card->>'business_id') is distinct from btrim(new.card->>'business_id') then
        new.business_edits := '{}'::jsonb;
    elsif new.business_edits <> '{}'::jsonb then
        new.card := new.card || new.business_edits;
    end if;
    return new;
end;
$$;

create or replace trigger nimbus_keep_business_edits
before update of card, business_edits on public.nimbus_360_order_snapshots
for each row execute function public.nimbus_keep_business_edits();

create or replace function public.nimbus_edit_business(
    p_order text, p_id uuid, p_technician text, p_changes jsonb, p_previous jsonb
) returns boolean language plpgsql security invoker set search_path = '' as $$
begin
    if jsonb_typeof(p_changes) is distinct from 'object' or p_changes = '{}'::jsonb
       or p_changes - array['phone_range','phone_range_start','discrete_phone_numbers','phone','contact_name'] <> '{}'::jsonb
    then return false; end if;
    update public.nimbus_360_order_snapshots s
       set business_edits = s.business_edits || p_changes
     where s.order_number = p_order and s.order_id = p_id
       and (p_technician is null or btrim(s.card->>'technician_name') = p_technician)
       and not exists (select 1 from jsonb_object_keys(p_changes) k
           where coalesce(s.card->k, 'null'::jsonb) is distinct from p_previous->k);
    return found;
end;
$$;

-- Lock the order like nimbus_store_pbx, but manual submissions may only create.
create or replace function public.nimbus_create_manual_pbx(
    p_order text, p_id uuid, p_technician text, p_domain text, p_created timestamptz, p_run text, p_data text
) returns boolean language plpgsql security invoker set search_path = '' as $$
declare snap public.nimbus_360_order_snapshots%rowtype;
begin
    select * into snap from public.nimbus_360_order_snapshots
     where order_number=p_order order by id desc limit 1 for update;
    if not found or snap.order_id is distinct from p_id
       or (p_technician is not null and btrim(snap.card->>'technician_name') is distinct from p_technician)
       or lower(btrim(coalesce(snap.customer_domain,snap.card->>'domain_number','')))
          not in ('','missing','accepted',lower(p_domain))
    then return false; end if;
    insert into public.nimbus_pbx_setups(order_number,domain,created_at,run_id,encrypted_data)
    values (p_order,p_domain,p_created,p_run,p_data) on conflict do nothing;
    if not found then return false; end if;
    update public.nimbus_360_order_snapshots set customer_domain=p_domain where id=snap.id;
    return true;
end;
$$;

revoke all on function public.nimbus_keep_business_edits() from public,anon,authenticated;
revoke all on function public.nimbus_edit_business(text,uuid,text,jsonb,jsonb) from public,anon,authenticated;
revoke all on function public.nimbus_create_manual_pbx(text,uuid,text,text,timestamptz,text,text) from public,anon,authenticated;
grant execute on function public.nimbus_edit_business(text,uuid,text,jsonb,jsonb) to service_role;
grant execute on function public.nimbus_create_manual_pbx(text,uuid,text,text,timestamptz,text,text) to service_role;
notify pgrst, 'reload schema';

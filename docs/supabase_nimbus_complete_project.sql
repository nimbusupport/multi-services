-- Apply after supabase_nimbus_360_orders.sql.
create index if not exists nimbus_360_business_project_idx
    on public.nimbus_360_order_snapshots ((btrim(card->>'business_id')));

create or replace function public.nimbus_keep_completed_project()
returns trigger language plpgsql set search_path = '' as $$
begin
    if old.card->>'project_completion' in ('manual','business_id')
       and new.order_number = old.order_number
       and btrim(new.card->>'business_id') is not distinct from btrim(old.card->>'business_id')
       and coalesce(btrim(new.card->>'project_number'),'') !~ '^0*[1-9][0-9]*$' then
        new.card := new.card || jsonb_build_object('project_number', old.card->>'project_number',
                                                  'project_completion', old.card->>'project_completion');
    end if;
    return new;
end;
$$;
revoke execute on function public.nimbus_keep_completed_project() from public, anon, authenticated;
create or replace trigger nimbus_keep_completed_project
before update of revision on public.nimbus_360_order_snapshots
for each row execute function public.nimbus_keep_completed_project();

create or replace function public.nimbus_complete_project(p_id uuid, p_order text, p_project text)
returns jsonb language plpgsql set search_path = '' as $$
declare
    snapshot jsonb;
    business text;
    project text;
    candidates integer;
begin
    select card into snapshot from public.nimbus_360_order_snapshots
    where order_id = p_id and order_number = p_order for update;
    if not found then return jsonb_build_object('state','missing'); end if;
    project := btrim(snapshot->>'project_number');
    if project ~ '^0*[1-9][0-9]*$' then
        return jsonb_build_object('state','existing','project_number',project);
    end if;
    business := btrim(snapshot->>'business_id');
    candidates := 0;
    if business ~ '^[0-9]{9}$' and business <> '000000000' then
        select count(distinct btrim(card->>'project_number')), min(btrim(card->>'project_number'))
        into candidates, project from public.nimbus_360_order_snapshots
        where btrim(card->>'business_id') = business and order_id <> p_id
          and btrim(card->>'project_number') ~ '^0*[1-9][0-9]*$'
          and card->>'project_completion' is distinct from 'business_id';
    end if;
    if candidates <> 1 then
        if p_project is null then
            return jsonb_build_object('state',case when candidates > 1 then 'ambiguous' else 'manual' end);
        end if;
        if length(p_project) > 20 or p_project !~ '^0*[1-9][0-9]*$' then
            raise exception 'Invalid project';
        end if;
        project := p_project;
    end if;
    update public.nimbus_360_order_snapshots
       set card = card || jsonb_build_object('project_number',project,'project_completion',
                      case when candidates = 1 then 'business_id' else 'manual' end)
     where order_id = p_id and order_number = p_order;
    return jsonb_build_object('state','saved','project_number',project,'automatic',candidates = 1);
end;
$$;
revoke execute on function public.nimbus_complete_project(uuid,text,text) from public, anon, authenticated;
grant execute on function public.nimbus_complete_project(uuid,text,text) to service_role;

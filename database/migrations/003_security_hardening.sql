-- 003_security_hardening.sql
-- Hardens profile role/approval protection, makes the authority RLS helper
-- approval-aware, validates evidence storage paths, and grants read access to
-- approved authority/admin accounts on the forward-looking risk/investigation
-- tables.

create or replace function public.is_service_role_request()
returns boolean
language plpgsql
stable
set search_path = public
as $$
declare
  claim_role text;
begin
  if current_user in ('service_role', 'postgres', 'supabase_admin') then
    return true;
  end if;

  -- Legacy PostgREST claim setting; may be absent on newer deployments.
  claim_role := nullif(current_setting('request.jwt.claim.role', true), '');
  if claim_role is null then
    begin
      claim_role :=
        nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'role';
    exception when others then
      claim_role := null;
    end;
  end if;

  return coalesce(claim_role, '') = 'service_role';
end;
$$;

create or replace function public.prevent_profile_role_change()
returns trigger
language plpgsql
security invoker
set search_path = public
as $$
begin
  if public.is_service_role_request() then
    return new;
  end if;

  if new.role is distinct from old.role then
    raise exception 'Only a service role or approved authority mechanism may change profile roles';
  end if;

  if new.authority_approval_status is distinct from old.authority_approval_status
     or new.approved_at is distinct from old.approved_at
     or new.approved_by is distinct from old.approved_by then
    raise exception 'Only a service role may change authority approval fields';
  end if;

  return new;
end;
$$;

drop trigger if exists protect_profile_role on public.profiles;
create trigger protect_profile_role
before update on public.profiles
for each row execute function public.prevent_profile_role_change();

create or replace function public.is_approved_authority()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.profiles
    where id = (select auth.uid())
      and (
        role = 'admin'
        or (role = 'authority' and authority_approval_status = 'approved')
      )
  );
$$;

drop policy if exists "Users create evidence for own complaints"
on public.complaint_evidence;
create policy "Users create evidence for own complaints"
on public.complaint_evidence for insert to authenticated
with check (
  exists (
    select 1 from public.complaints c
    where c.id = complaint_evidence.complaint_id
      and c.user_id = (select auth.uid())
  )
  and storage_path like
    (select auth.uid())::text || '/' || complaint_id::text || '/%'
);

do $$
declare
  tbl text;
begin
  foreach tbl in array array[
    'complaint_groups',
    'complaint_group_members',
    'risk_assessments',
    'investigations',
    'evidence_requests',
    'recommendations'
  ]
  loop
    execute format(
      'drop policy if exists %I on public.%I',
      tbl || '_authority_read_all', tbl
    );
    execute format(
      'create policy %I on public.%I for select to authenticated '
      'using (public.is_approved_authority())',
      tbl || '_authority_read_all', tbl
    );
  end loop;
end;
$$;

-- 010_authority_management.sql
-- Complete Authority Management: dedicated authority profiles, immutable
-- activity audit log, suspended account status, complaint jurisdiction fields
-- and row-level security. Idempotent and safe to re-apply.

-- ---------------------------------------------------------------------------
-- Allow "suspended" on profiles.authority_approval_status so suspended
-- authority accounts are denied by existing backend + RLS approval checks.
-- ---------------------------------------------------------------------------
alter table public.profiles
  drop constraint if exists profiles_authority_approval_status_check;

alter table public.profiles
  add constraint profiles_authority_approval_status_check
  check (authority_approval_status in (
    'not_applicable', 'pending', 'approved', 'suspended', 'rejected'
  ));

-- ---------------------------------------------------------------------------
-- Optional jurisdiction columns on citizen complaints. Legacy rows may keep
-- null jurisdiction; backend treats null jurisdiction as unassigned/legacy.
-- ---------------------------------------------------------------------------
alter table public.complaints add column if not exists state text;
alter table public.complaints add column if not exists district text;
alter table public.complaints add column if not exists city text;

create index if not exists complaints_jurisdiction_idx
  on public.complaints(state, district, city);

-- ---------------------------------------------------------------------------
-- Admin helper used by RLS policies
-- ---------------------------------------------------------------------------
create or replace function public.is_admin_user()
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
      and role = 'admin'
  );
$$;

revoke all on function public.is_admin_user() from public;
revoke all on function public.is_admin_user() from anon;
grant execute on function public.is_admin_user() to authenticated;
grant execute on function public.is_admin_user() to service_role;

-- ---------------------------------------------------------------------------
-- Authority profiles (one row per authority account profile)
-- ---------------------------------------------------------------------------
create table if not exists public.authority_profiles (
  id uuid primary key default gen_random_uuid(),
  profile_id uuid not null unique references public.profiles(id) on delete cascade,
  employee_id text,
  department text,
  designation text,
  authority_type text not null default 'Other',
  state text,
  district text,
  city text,
  office_address text,
  approval_status text not null default 'pending_approval',
  last_login_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint authority_profiles_authority_type_check check (
    authority_type in (
      'Municipal Corporation',
      'Traffic Police',
      'Highway Authority',
      'Public Works Department',
      'Local Road Safety Department',
      'Other'
    )
  ),
  constraint authority_profiles_approval_status_check check (
    approval_status in ('pending_approval', 'active', 'suspended', 'rejected')
  ),
  constraint authority_profiles_employee_id_length_check check (
    employee_id is null or char_length(employee_id) <= 80
  )
);

create unique index if not exists authority_profiles_employee_id_unique_idx
  on public.authority_profiles(lower(employee_id))
  where employee_id is not null;

create index if not exists authority_profiles_status_idx
  on public.authority_profiles(approval_status, created_at desc);
create index if not exists authority_profiles_jurisdiction_idx
  on public.authority_profiles(state, district, city);
create index if not exists authority_profiles_department_idx
  on public.authority_profiles(department);

drop trigger if exists authority_profiles_updated_at on public.authority_profiles;
create trigger authority_profiles_updated_at
before update on public.authority_profiles
for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Authority activity audit log (append-only for non-service roles)
-- ---------------------------------------------------------------------------
create table if not exists public.authority_activity_logs (
  id uuid primary key default gen_random_uuid(),
  authority_profile_id uuid not null
    references public.authority_profiles(id) on delete cascade,
  actor_profile_id uuid references public.profiles(id) on delete set null,
  action text not null,
  description text not null,
  previous_value jsonb,
  new_value jsonb,
  created_at timestamptz not null default now(),
  constraint authority_activity_logs_action_check check (
    action in (
      'account_created',
      'profile_updated',
      'account_approved',
      'account_rejected',
      'account_suspended',
      'account_reactivated',
      'password_reset_requested',
      'jurisdiction_changed',
      'last_login',
      'status_changed'
    )
  )
);

create index if not exists authority_activity_logs_authority_idx
  on public.authority_activity_logs(authority_profile_id, created_at desc);
create index if not exists authority_activity_logs_actor_idx
  on public.authority_activity_logs(actor_profile_id, created_at desc);
create index if not exists authority_activity_logs_created_at_idx
  on public.authority_activity_logs(created_at desc);

-- ---------------------------------------------------------------------------
-- Triggers: only the backend service role may create authority profiles or
-- change protected approval/profile-link fields; audit rows are append-only.
-- ---------------------------------------------------------------------------
create or replace function public.prevent_authority_profile_protected_changes()
returns trigger
language plpgsql
security invoker
set search_path = public
as $$
begin
  if public.is_service_role_request() then
    if tg_op = 'DELETE' then
      return old;
    end if;
    return new;
  end if;

  if tg_op = 'INSERT' then
    raise exception 'Only the backend service role may create authority profiles';
  end if;
  if tg_op = 'DELETE' then
    raise exception 'Only the backend service role may delete authority profiles';
  end if;
  if new.profile_id is distinct from old.profile_id
     or new.approval_status is distinct from old.approval_status then
    raise exception 'Only the backend service role may change authority account status fields';
  end if;
  return new;
end;
$$;

drop trigger if exists protect_authority_profile_fields on public.authority_profiles;
create trigger protect_authority_profile_fields
before insert or update or delete on public.authority_profiles
for each row execute function public.prevent_authority_profile_protected_changes();

create or replace function public.prevent_authority_activity_mutation()
returns trigger
language plpgsql
security invoker
set search_path = public
as $$
begin
  if public.is_service_role_request() then
    if tg_op = 'DELETE' then
      return old;
    end if;
    return new;
  end if;
  raise exception 'Authority activity history is append-only';
end;
$$;

drop trigger if exists protect_authority_activity_logs on public.authority_activity_logs;
create trigger protect_authority_activity_logs
before update or delete on public.authority_activity_logs
for each row execute function public.prevent_authority_activity_mutation();

-- ---------------------------------------------------------------------------
-- Backfill existing authority profiles so legacy accounts remain usable.
-- ---------------------------------------------------------------------------
insert into public.authority_profiles (
  profile_id,
  department,
  designation,
  authority_type,
  approval_status,
  created_at,
  updated_at
)
select
  p.id,
  null,
  null,
  'Other',
  case p.authority_approval_status
    when 'approved' then 'active'
    when 'pending' then 'pending_approval'
    when 'rejected' then 'rejected'
    when 'suspended' then 'suspended'
    else 'pending_approval'
  end,
  p.created_at,
  p.updated_at
from public.profiles p
where p.role = 'authority'
on conflict (profile_id) do nothing;

-- ---------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------
alter table public.authority_profiles enable row level security;
alter table public.authority_activity_logs enable row level security;

grant select on public.authority_profiles to authenticated;
grant select on public.authority_activity_logs to authenticated;
grant all on public.authority_profiles to service_role;
grant all on public.authority_activity_logs to service_role;

drop policy if exists "authority_profiles_admin_select" on public.authority_profiles;
create policy "authority_profiles_admin_select"
on public.authority_profiles for select to authenticated
using (public.is_admin_user());

drop policy if exists "authority_profiles_own_select" on public.authority_profiles;
create policy "authority_profiles_own_select"
on public.authority_profiles for select to authenticated
using (profile_id = (select auth.uid()));

drop policy if exists "authority_activity_logs_admin_select" on public.authority_activity_logs;
create policy "authority_activity_logs_admin_select"
on public.authority_activity_logs for select to authenticated
using (public.is_admin_user());

-- No insert/update/delete policies are granted to authenticated users:
-- authority management writes happen only through the backend service role
-- after the Admin role has been verified.

notify pgrst, 'reload schema';

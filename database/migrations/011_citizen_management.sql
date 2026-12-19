-- Citizen administration, suspension enforcement, and append-only audit history.
alter table public.profiles
  add column if not exists account_status text not null default 'active'
    check (account_status in ('active', 'suspended')),
  add column if not exists last_login_at timestamptz;

create index if not exists profiles_citizens_status_created_idx
  on public.profiles(account_status, created_at desc) where role = 'citizen';
create unique index if not exists profiles_phone_number_unique_idx
  on public.profiles(phone_number) where phone_number is not null and phone_number <> '';

create table if not exists public.citizen_activity_logs (
  id uuid primary key default gen_random_uuid(),
  citizen_profile_id uuid not null references public.profiles(id) on delete restrict,
  actor_profile_id uuid references public.profiles(id) on delete set null,
  action text not null check (action in (
    'account_registered', 'profile_updated', 'complaint_submitted', 'evidence_uploaded',
    'account_suspended', 'account_reactivated', 'password_reset_requested', 'successful_login'
  )),
  description text not null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
create index if not exists citizen_activity_logs_citizen_created_idx
  on public.citizen_activity_logs(citizen_profile_id, created_at desc);
create index if not exists citizen_activity_logs_actor_created_idx
  on public.citizen_activity_logs(actor_profile_id, created_at desc);

alter table public.citizen_activity_logs enable row level security;
grant select on public.citizen_activity_logs to authenticated;
grant all on public.citizen_activity_logs to service_role;
drop policy if exists citizen_activity_logs_admin_select on public.citizen_activity_logs;
create policy citizen_activity_logs_admin_select on public.citizen_activity_logs
  for select to authenticated using (public.is_admin_user());

create or replace function public.is_active_citizen(p_profile_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from public.profiles p
    where p.id = p_profile_id and p.role = 'citizen' and p.account_status = 'active'
  );
$$;
revoke all on function public.is_active_citizen(uuid) from public;
grant execute on function public.is_active_citizen(uuid) to authenticated, service_role;

-- Restrict self-updates to ordinary profile fields and prevent citizens from
-- changing status, role, or administrative approval data through direct REST.
create or replace function public.protect_citizen_management_fields()
returns trigger language plpgsql security invoker set search_path = public as $$
begin
  if public.is_service_role_request() then return new; end if;
  if new.account_status is distinct from old.account_status
     or new.last_login_at is distinct from old.last_login_at then
    raise exception 'Only the backend may change citizen account status or login history';
  end if;
  return new;
end;
$$;
drop trigger if exists protect_citizen_management_fields on public.profiles;
create trigger protect_citizen_management_fields before update on public.profiles
  for each row execute function public.protect_citizen_management_fields();

drop policy if exists "Users create own complaints" on public.complaints;
create policy "Active citizens create own complaints" on public.complaints
  for insert to authenticated
  with check ((select auth.uid()) = user_id and public.is_active_citizen(user_id));

drop policy if exists "Users create evidence for own complaints" on public.complaint_evidence;
create policy "Active citizens create evidence for own complaints" on public.complaint_evidence
  for insert to authenticated with check (
    public.is_active_citizen((select auth.uid()))
    and exists (select 1 from public.complaints c
      where c.id = complaint_evidence.complaint_id
        and c.user_id = (select auth.uid()))
    and storage_path like (select auth.uid())::text || '/' || complaint_id::text || '/%'
  );

drop policy if exists "Users upload evidence to their own folder" on storage.objects;
create policy "Active citizens upload evidence to their own folder" on storage.objects
  for insert to authenticated with check (
    bucket_id = 'roadsage-evidence'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and public.is_active_citizen((select auth.uid()))
    and exists (select 1 from public.complaints c
      where c.user_id = (select auth.uid())
        and (storage.foldername(name))[2] = c.id::text)
  );

notify pgrst, 'reload schema';

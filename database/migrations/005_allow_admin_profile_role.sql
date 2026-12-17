-- 005_allow_admin_profile_role.sql
-- Ensures the live profiles.role check constraint permits the admin role used
-- by the role-aware backend and dashboards. Idempotent: safe to re-apply.

alter table public.profiles
  drop constraint if exists profiles_role_check;

alter table public.profiles
  add constraint profiles_role_check
  check (role in ('citizen', 'authority', 'admin'));

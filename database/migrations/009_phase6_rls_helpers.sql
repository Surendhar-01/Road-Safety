-- 009_phase6_rls_helpers.sql
-- Fixes citizen-scoped RLS reads on Phase 5 tables. The previous policies on
-- risk_discoveries and investigations joined complaint_group_members, which
-- itself has row-level security and no citizen read policy, so the subquery
-- always returned no rows for citizens. A security-definer helper checks
-- ownership without granting direct access to grouping tables.

create or replace function public.citizen_owns_complaint_group(p_group_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.complaint_group_members cgm
    join public.complaints c on c.id = cgm.complaint_id
    where cgm.complaint_group_id = p_group_id
      and c.user_id = (select auth.uid())
  );
$$;

revoke all on function public.citizen_owns_complaint_group(uuid) from public;
revoke all on function public.citizen_owns_complaint_group(uuid) from anon;
grant execute on function public.citizen_owns_complaint_group(uuid) to authenticated;
grant execute on function public.citizen_owns_complaint_group(uuid) to service_role;

drop policy if exists "risk_discoveries_citizen_read_own_group" on public.risk_discoveries;
create policy "risk_discoveries_citizen_read_own_group"
on public.risk_discoveries for select to authenticated
using (public.citizen_owns_complaint_group(complaint_group_id));

drop policy if exists "investigations_citizen_read_own" on public.investigations;
create policy "investigations_citizen_read_own"
on public.investigations for select to authenticated
using (public.citizen_owns_complaint_group(complaint_group_id));

notify pgrst, 'reload schema';

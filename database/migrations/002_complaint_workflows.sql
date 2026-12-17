alter table public.complaints
  drop constraint if exists complaints_status_check;

alter table public.complaints
  add constraint complaints_status_check
  check (status in (
    'submitted',
    'under_review',
    'investigation_required',
    'investigating',
    'resolved',
    'rejected'
  ));

create or replace function public.prevent_citizen_status_change()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  account_role text;
begin
  select role into account_role
  from public.profiles
  where id = auth.uid();

  if account_role = 'citizen'
     and new.status is distinct from old.status then
    raise exception 'Citizens cannot change complaint status';
  end if;
  return new;
end;
$$;

drop trigger if exists protect_complaint_status on public.complaints;
create trigger protect_complaint_status
before update on public.complaints
for each row execute function public.prevent_citizen_status_change();

drop policy if exists "complaints_authority_update_status" on public.complaints;
create policy "complaints_authority_update_status"
on public.complaints for update to authenticated
using (public.is_approved_authority())
with check (public.is_approved_authority());

drop policy if exists "complaints_admin_read_all" on public.complaints;
create policy "complaints_admin_read_all"
on public.complaints for select to authenticated
using (
  exists (
    select 1
    from public.profiles p
    where p.id = auth.uid()
      and p.role = 'admin'
  )
);

drop policy if exists "complaints_authority_read_all" on public.complaints;
create policy "complaints_authority_read_all"
on public.complaints for select to authenticated
using (public.is_approved_authority());

drop policy if exists "complaints_own_delete" on public.complaints;
create policy "complaints_own_delete"
on public.complaints for delete to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists "complaint_evidence_admin_read_all" on public.complaint_evidence;
create policy "complaint_evidence_admin_read_all"
on public.complaint_evidence for select to authenticated
using (
  exists (
    select 1
    from public.profiles p
    where p.id = auth.uid()
      and p.role = 'admin'
  )
);

drop policy if exists "complaint_evidence_authority_read_all" on public.complaint_evidence;
create policy "complaint_evidence_authority_read_all"
on public.complaint_evidence for select to authenticated
using (public.is_approved_authority());

drop policy if exists "Users delete evidence from their own folder"
on storage.objects;
create policy "Users delete evidence from their own folder"
on storage.objects for delete to authenticated
using (
  bucket_id = 'roadsage-evidence'
  and (storage.foldername(name))[1] = (select auth.uid())::text
);

drop policy if exists "Authority and admin can read evidence"
on storage.objects;
create policy "Authority and admin can read evidence"
on storage.objects for select to authenticated
using (
  bucket_id = 'roadsage-evidence'
  and (
    (storage.foldername(name))[1] = (select auth.uid())::text
    or exists (
      select 1
      from public.profiles p
      where p.id = auth.uid()
        and p.role = 'admin'
    )
    or public.is_approved_authority()
  )
);

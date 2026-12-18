-- 007_phase5_investigations.sql
-- Phase 5: Hidden road risk discoveries, authority-managed investigations,
-- controlled evidence requests, citizen evidence submissions, in-app
-- notifications and investigation audit trail. Idempotent and safe to re-apply.

-- ---------------------------------------------------------------------------
-- New helper: approved authority officer (admin remains read-only for workflow)
-- ---------------------------------------------------------------------------
create or replace function public.is_approved_authority_officer()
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
      and role = 'authority'
      and authority_approval_status = 'approved'
  );
$$;

-- ---------------------------------------------------------------------------
-- Risk discoveries
-- ---------------------------------------------------------------------------
create table if not exists public.risk_discoveries (
  id uuid primary key default gen_random_uuid(),
  complaint_group_id uuid not null references public.complaint_groups(id) on delete cascade,
  title text not null,
  description text not null,
  risk_category text not null,
  risk_level text not null default 'low',
  risk_score double precision not null,
  confidence double precision not null,
  latitude double precision,
  longitude double precision,
  location_label text,
  supporting_complaint_ids uuid[] not null default '{}'::uuid[],
  supporting_ai_findings jsonb not null default '[]'::jsonb,
  text_findings jsonb not null default '[]'::jsonb,
  relationship_explanation text not null,
  discovery_explanation text not null,
  evidence_gaps jsonb not null default '[]'::jsonb,
  missing_information jsonb not null default '[]'::jsonb,
  evidence_summary jsonb not null default '{}'::jsonb,
  discovery_status text not null default 'pending_review',
  model text,
  analyzed_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint risk_discoveries_risk_category_check check (
    risk_category in (
      'Pedestrian safety risk',
      'Road infrastructure risk',
      'Poor visibility risk',
      'Night-time safety risk',
      'Unsafe intersection risk',
      'School-zone safety risk',
      'Two-wheeler safety risk',
      'Drainage and waterlogging risk',
      'Road signage and marking risk',
      'Other emerging road risks'
    )
  ),
  constraint risk_discoveries_risk_level_check check (
    risk_level in ('low', 'medium', 'high', 'critical')
  ),
  constraint risk_discoveries_risk_score_check check (risk_score between 0 and 100),
  constraint risk_discoveries_confidence_check check (confidence between 0 and 1),
  constraint risk_discoveries_status_check check (
    discovery_status in (
      'pending_review',
      'requires_information',
      'investigation_proposed',
      'under_investigation',
      'authority_verified',
      'dismissed'
    )
  ),
  constraint risk_discoveries_latitude_check check (latitude is null or latitude between -90 and 90),
  constraint risk_discoveries_longitude_check check (longitude is null or longitude between -180 and 180)
);

create unique index if not exists risk_discoveries_group_unique_idx
  on public.risk_discoveries(complaint_group_id);
create index if not exists risk_discoveries_status_idx
  on public.risk_discoveries(discovery_status, created_at desc);
create index if not exists risk_discoveries_category_idx
  on public.risk_discoveries(risk_category);
create index if not exists risk_discoveries_risk_level_idx
  on public.risk_discoveries(risk_level, risk_score desc);
create index if not exists risk_discoveries_created_at_idx
  on public.risk_discoveries(created_at desc);

drop trigger if exists risk_discoveries_updated_at on public.risk_discoveries;
create trigger risk_discoveries_updated_at
before update on public.risk_discoveries
for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Investigations: reconcile legacy live constraints with Phase 5 workflow
-- ---------------------------------------------------------------------------
alter table public.investigations
  add column if not exists risk_discovery_id uuid;
alter table public.investigations
  add column if not exists priority text not null default 'medium';
alter table public.investigations
  add column if not exists supporting_evidence jsonb not null default '{}'::jsonb;
alter table public.investigations
  add column if not exists conclusion text;
alter table public.investigations
  add column if not exists rejection_reason text;
alter table public.investigations
  add column if not exists ai_suggested boolean not null default true;
alter table public.investigations
  add column if not exists evidence_request_suggestions jsonb not null default '[]'::jsonb;
alter table public.investigations
  add column if not exists approved_by uuid references public.profiles(id) on delete set null;
alter table public.investigations
  add column if not exists approved_at timestamptz;
alter table public.investigations
  add column if not exists rejected_by uuid references public.profiles(id) on delete set null;
alter table public.investigations
  add column if not exists rejected_at timestamptz;
alter table public.investigations
  add column if not exists started_at timestamptz;
alter table public.investigations
  add column if not exists completed_by uuid references public.profiles(id) on delete set null;
alter table public.investigations
  add column if not exists completed_at timestamptz;
alter table public.investigations
  add column if not exists last_action_by uuid references public.profiles(id) on delete set null;
alter table public.investigations
  add column if not exists last_action_at timestamptz;

do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'investigations_risk_discovery_id_fkey'
  ) then
    alter table public.investigations
      add constraint investigations_risk_discovery_id_fkey
      foreign key (risk_discovery_id) references public.risk_discoveries(id) on delete set null;
  end if;
end $$;

-- Map any legacy status values before tightening the constraint.
update public.investigations
set investigation_status = case investigation_status
  when 'open' then 'pending_review'
  when 'pending' then 'pending_review'
  when 'collecting_evidence' then 'awaiting_evidence'
  when 'evidence_requested' then 'awaiting_evidence'
  when 'under_review' then 'in_progress'
  when 'in_progress' then 'in_progress'
  when 'completed' then 'completed'
  when 'closed' then 'completed'
  when 'rejected' then 'rejected'
  when 'approved' then 'approved'
  when 'awaiting_evidence' then 'awaiting_evidence'
  when 'pending_review' then 'pending_review'
  else investigation_status
end;

update public.investigations
set missing_information = '[]'::jsonb
where jsonb_typeof(missing_information) is distinct from 'array';
update public.investigations
set priority = case priority
  when 'urgent' then 'high'
  when 'low' then 'low'
  when 'medium' then 'medium'
  when 'high' then 'high'
  when 'critical' then 'critical'
  else 'medium'
end;

alter table public.investigations
  alter column investigation_status set default 'pending_review';
alter table public.investigations
  alter column missing_information set default '[]'::jsonb;
alter table public.investigations
  drop constraint if exists investigations_investigation_status_check;
alter table public.investigations
  add constraint investigations_investigation_status_check
  check (investigation_status in (
    'pending_review', 'approved', 'in_progress', 'awaiting_evidence', 'completed', 'rejected'
  ));
alter table public.investigations
  drop constraint if exists investigations_priority_check;
alter table public.investigations
  add constraint investigations_priority_check
  check (priority in ('low', 'medium', 'high', 'critical'));

create unique index if not exists investigations_risk_discovery_unique_idx
  on public.investigations(risk_discovery_id);
create unique index if not exists investigations_group_discovery_unique_idx
  on public.investigations(complaint_group_id, risk_discovery_id);
create index if not exists investigations_status_idx
  on public.investigations(investigation_status, updated_at desc);
create index if not exists investigations_priority_idx
  on public.investigations(priority, updated_at desc);
create index if not exists investigations_updated_at_idx
  on public.investigations(updated_at desc);

drop trigger if exists investigations_updated_at on public.investigations;
create trigger investigations_updated_at
before update on public.investigations
for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Evidence requests: reconcile legacy live constraints with Phase 5 requests
-- ---------------------------------------------------------------------------
alter table public.evidence_requests
  add column if not exists target_area_label text;
alter table public.evidence_requests
  add column if not exists published_at timestamptz;
alter table public.evidence_requests
  add column if not exists updated_at timestamptz not null default now();
alter table public.evidence_requests
  add column if not exists fulfilled_at timestamptz;
alter table public.evidence_requests
  add column if not exists cancelled_at timestamptz;
alter table public.evidence_requests
  add column if not exists submission_count integer not null default 0;

update public.evidence_requests
set request_status = case request_status
  when 'pending' then 'open'
  when 'open' then 'open'
  when 'partially_fulfilled' then 'open'
  when 'fulfilled' then 'fulfilled'
  when 'expired' then 'expired'
  when 'cancelled' then 'cancelled'
  else 'open'
end;
update public.evidence_requests
set requested_evidence_type = case requested_evidence_type
  when 'image' then 'photo'
  when 'photo' then 'photo'
  when 'observation' then 'observation'
  when 'photo_and_observation' then 'photo_and_observation'
  when 'video' then 'video'
  when 'audio' then 'audio'
  when 'multiple' then 'multiple'
  else 'photo'
end;

alter table public.evidence_requests
  alter column request_status set default 'open';
alter table public.evidence_requests
  drop constraint if exists evidence_requests_request_status_check;
alter table public.evidence_requests
  add constraint evidence_requests_request_status_check
  check (request_status in ('open', 'fulfilled', 'expired', 'cancelled'));
alter table public.evidence_requests
  drop constraint if exists evidence_requests_requested_evidence_type_check;
alter table public.evidence_requests
  add constraint evidence_requests_requested_evidence_type_check
  check (requested_evidence_type in (
    'photo', 'observation', 'photo_and_observation', 'video', 'audio', 'multiple'
  ));
alter table public.evidence_requests
  drop constraint if exists evidence_requests_submission_count_check;
alter table public.evidence_requests
  add constraint evidence_requests_submission_count_check
  check (submission_count >= 0);

create index if not exists evidence_requests_status_expires_idx
  on public.evidence_requests(request_status, expires_at);
create index if not exists evidence_requests_created_at_idx
  on public.evidence_requests(created_at desc);
create index if not exists evidence_requests_requested_by_idx
  on public.evidence_requests(requested_by);

drop trigger if exists evidence_requests_updated_at on public.evidence_requests;
create trigger evidence_requests_updated_at
before update on public.evidence_requests
for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Citizen evidence submissions (stored separately from original complaints)
-- ---------------------------------------------------------------------------
create table if not exists public.evidence_submissions (
  id uuid primary key default gen_random_uuid(),
  evidence_request_id uuid not null references public.evidence_requests(id) on delete cascade,
  investigation_id uuid not null references public.investigations(id) on delete cascade,
  submitted_by uuid not null references public.profiles(id) on delete cascade,
  observation text,
  file_type text,
  storage_path text,
  latitude double precision,
  longitude double precision,
  consent_given boolean not null default false,
  status text not null default 'submitted',
  review_notes text,
  reviewed_by uuid references public.profiles(id) on delete set null,
  reviewed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint evidence_submissions_status_check check (
    status in ('submitted', 'under_review', 'accepted', 'rejected')
  ),
  constraint evidence_submissions_file_type_check check (
    file_type is null or file_type in ('jpg', 'jpeg', 'png', 'webp', 'mp3', 'wav', 'mp4')
  ),
  constraint evidence_submissions_content_check check (
    (observation is not null and char_length(btrim(observation)) > 0)
    or (storage_path is not null and char_length(btrim(storage_path)) > 0)
  ),
  constraint evidence_submissions_observation_length_check check (
    observation is null or char_length(observation) <= 2000
  ),
  constraint evidence_submissions_consent_check check (consent_given is true),
  constraint evidence_submissions_latitude_check check (latitude is null or latitude between -90 and 90),
  constraint evidence_submissions_longitude_check check (longitude is null or longitude between -180 and 180),
  constraint evidence_submissions_storage_pair_check check (
    (file_type is null and storage_path is null)
    or (file_type is not null and storage_path is not null)
  )
);

create index if not exists evidence_submissions_request_idx
  on public.evidence_submissions(evidence_request_id, created_at desc);
create index if not exists evidence_submissions_investigation_idx
  on public.evidence_submissions(investigation_id, created_at desc);
create index if not exists evidence_submissions_submitter_idx
  on public.evidence_submissions(submitted_by, created_at desc);
create index if not exists evidence_submissions_status_idx
  on public.evidence_submissions(status);

drop trigger if exists evidence_submissions_updated_at on public.evidence_submissions;
create trigger evidence_submissions_updated_at
before update on public.evidence_submissions
for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Investigation audit trail (who did what and when)
-- ---------------------------------------------------------------------------
create table if not exists public.investigation_actions (
  id uuid primary key default gen_random_uuid(),
  investigation_id uuid not null references public.investigations(id) on delete cascade,
  actor_id uuid references public.profiles(id) on delete set null,
  action text not null,
  reason text,
  details jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  constraint investigation_actions_action_check check (
    action in (
      'proposed', 'approved', 'rejected', 'assigned', 'started',
      'status_changed', 'completed', 'conclusion_recorded',
      'evidence_request_published', 'evidence_request_cancelled',
      'evidence_submitted', 'evidence_reviewed', 'evidence_request_expired'
    )
  )
);

create index if not exists investigation_actions_investigation_idx
  on public.investigation_actions(investigation_id, created_at desc);
create index if not exists investigation_actions_actor_idx
  on public.investigation_actions(actor_id, created_at desc);
create index if not exists investigation_actions_created_at_idx
  on public.investigation_actions(created_at desc);

-- ---------------------------------------------------------------------------
-- In-app notifications
-- ---------------------------------------------------------------------------
create table if not exists public.notifications (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  notification_type text not null,
  title text not null,
  message text not null,
  related_investigation_id uuid references public.investigations(id) on delete set null,
  related_evidence_request_id uuid references public.evidence_requests(id) on delete set null,
  related_risk_discovery_id uuid references public.risk_discoveries(id) on delete set null,
  is_read boolean not null default false,
  read_at timestamptz,
  created_at timestamptz not null default now(),
  constraint notifications_type_check check (
    notification_type in (
      'investigation_status', 'investigation_completed',
      'evidence_request', 'evidence_submission'
    )
  )
);

create index if not exists notifications_user_created_idx
  on public.notifications(user_id, created_at desc);
create index if not exists notifications_unread_idx
  on public.notifications(user_id, is_read);

-- ---------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------
alter table public.risk_discoveries enable row level security;
alter table public.evidence_submissions enable row level security;
alter table public.investigation_actions enable row level security;
alter table public.notifications enable row level security;

grant select on public.risk_discoveries to authenticated;
grant select on public.evidence_submissions to authenticated;
grant select on public.investigation_actions to authenticated;
grant select, update on public.notifications to authenticated;
grant all on public.risk_discoveries to service_role;
grant all on public.evidence_submissions to service_role;
grant all on public.investigation_actions to service_role;
grant all on public.notifications to service_role;

-- Risk discoveries: authority/admin read all; citizens only discoveries for
-- groups that contain one of their own complaints. Writes are workflow actions
-- performed by the backend after role checks.
drop policy if exists "risk_discoveries_authority_read" on public.risk_discoveries;
create policy "risk_discoveries_authority_read"
on public.risk_discoveries for select to authenticated
using (public.is_approved_authority());

drop policy if exists "risk_discoveries_citizen_read_own_group" on public.risk_discoveries;
create policy "risk_discoveries_citizen_read_own_group"
on public.risk_discoveries for select to authenticated
using (
  exists (
    select 1
    from public.complaint_group_members cgm
    join public.complaints c on c.id = cgm.complaint_id
    where cgm.complaint_group_id = risk_discoveries.complaint_group_id
      and c.user_id = (select auth.uid())
  )
);

drop policy if exists "risk_discoveries_authority_officer_manage" on public.risk_discoveries;
create policy "risk_discoveries_authority_officer_manage"
on public.risk_discoveries for all to authenticated
using (public.is_approved_authority_officer())
with check (public.is_approved_authority_officer());

-- Investigations: keep admin and authority read access, but only approved
-- authority officers may mutate investigations directly.
drop policy if exists "investigations_authority_manage" on public.investigations;
drop policy if exists "investigations_authority_officer_manage" on public.investigations;
create policy "investigations_authority_officer_manage"
on public.investigations for all to authenticated
using (public.is_approved_authority_officer())
with check (public.is_approved_authority_officer());

drop policy if exists "investigations_authority_read_all" on public.investigations;
create policy "investigations_authority_read_all"
on public.investigations for select to authenticated
using (public.is_approved_authority());

drop policy if exists "investigations_citizen_read_own" on public.investigations;
create policy "investigations_citizen_read_own"
on public.investigations for select to authenticated
using (
  complaint_group_id in (
    select cgm.complaint_group_id
    from public.complaint_group_members cgm
    join public.complaints c on c.id = cgm.complaint_id
    where c.user_id = (select auth.uid())
  )
);

-- Evidence requests: authority/admin read all; only approved authority
-- officers mutate; authenticated citizens can read active public requests.
drop policy if exists "evidence_requests_authority_manage" on public.evidence_requests;
drop policy if exists "evidence_requests_authority_officer_manage" on public.evidence_requests;
create policy "evidence_requests_authority_officer_manage"
on public.evidence_requests for all to authenticated
using (public.is_approved_authority_officer())
with check (public.is_approved_authority_officer());

drop policy if exists "evidence_requests_authority_read_all" on public.evidence_requests;
create policy "evidence_requests_authority_read_all"
on public.evidence_requests for select to authenticated
using (public.is_approved_authority());

drop policy if exists "evidence_requests_public_active_read" on public.evidence_requests;
create policy "evidence_requests_public_active_read"
on public.evidence_requests for select to authenticated
using (
  request_status = 'open'
  and (expires_at is null or expires_at > now())
);

-- Evidence submissions: citizens read only their own submissions; authority
-- and admin can read all. Inserts/updates happen through the backend service
-- role so consent and storage paths are validated before storage.
drop policy if exists "evidence_submissions_own_read" on public.evidence_submissions;
create policy "evidence_submissions_own_read"
on public.evidence_submissions for select to authenticated
using (submitted_by = (select auth.uid()));

drop policy if exists "evidence_submissions_authority_read" on public.evidence_submissions;
create policy "evidence_submissions_authority_read"
on public.evidence_submissions for select to authenticated
using (public.is_approved_authority());

-- Audit trail: authority/admin read-only.
drop policy if exists "investigation_actions_authority_read" on public.investigation_actions;
create policy "investigation_actions_authority_read"
on public.investigation_actions for select to authenticated
using (public.is_approved_authority());

-- Notifications: own notifications only; users can mark their own as read.
drop policy if exists "notifications_own_read" on public.notifications;
create policy "notifications_own_read"
on public.notifications for select to authenticated
using (user_id = (select auth.uid()));

drop policy if exists "notifications_own_update" on public.notifications;
create policy "notifications_own_update"
on public.notifications for update to authenticated
using (user_id = (select auth.uid()))
with check (user_id = (select auth.uid()));

-- Ask PostgREST to pick up the new tables/columns immediately.
notify pgrst, 'reload schema';

-- 006_reconcile_phase4_schema.sql
-- Reconciles the live database constraints and RLS policies with the schema
-- expected by the application (migrations 001-004). The live project still
-- carried older constraint values (snake_case complaint categories,
-- text/image/voice observation types, generic evidence file types, and old
-- citizen read policies on grouping/risk tables). Idempotent and safe to
-- re-apply.

-- ---------------------------------------------------------------------------
-- Profiles: restore citizen_category used by the app/auth profile shape
-- ---------------------------------------------------------------------------
alter table public.profiles
  add column if not exists citizen_category text;
alter table public.profiles
  drop constraint if exists profiles_citizen_category_check;
alter table public.profiles
  add constraint profiles_citizen_category_check
  check (
    citizen_category is null
    or citizen_category in ('general', 'driver', 'rider', 'pedestrian')
  );

-- ---------------------------------------------------------------------------
-- Complaints: align category/observation_type/severity with app + migration 001
-- ---------------------------------------------------------------------------
alter table public.complaints
  drop constraint if exists complaints_category_check;

alter table public.complaints
  drop constraint if exists complaints_observation_type_check;
alter table public.complaints
  add constraint complaints_observation_type_check
  check (observation_type in (
    'public_complaint', 'driver', 'rider', 'pedestrian', 'near_miss'
  ));

alter table public.complaints
  drop constraint if exists complaints_severity_check;
alter table public.complaints
  alter column severity drop default;
alter table public.complaints
  add constraint complaints_severity_check
  check (severity in ('low', 'medium', 'high', 'critical'));

-- ---------------------------------------------------------------------------
-- Complaint evidence: extension-style file types used by the upload flow
-- ---------------------------------------------------------------------------
alter table public.complaint_evidence
  drop constraint if exists complaint_evidence_file_type_check;
alter table public.complaint_evidence
  add constraint complaint_evidence_file_type_check
  check (file_type in ('jpg', 'jpeg', 'png', 'webp', 'mp3', 'wav', 'mp4'));

-- ---------------------------------------------------------------------------
-- Complaint groups: AI grouping lifecycle statuses
-- ---------------------------------------------------------------------------
update public.complaint_groups
set group_status = case group_status
  when 'pending' then 'active'
  when 'under_review' then 'investigating'
  when 'closed' then 'archived'
  else group_status
end
where group_status in ('pending', 'under_review', 'closed');

alter table public.complaint_groups
  drop constraint if exists complaint_groups_group_status_check;
alter table public.complaint_groups
  alter column group_status set default 'active';
alter table public.complaint_groups
  add constraint complaint_groups_group_status_check
  check (group_status in ('active', 'investigating', 'resolved', 'archived'));

-- ---------------------------------------------------------------------------
-- Complaint group members: defaults and relationship constraint from 001
-- ---------------------------------------------------------------------------
update public.complaint_group_members
set relationship_type = 'related'
where relationship_type not in ('related', 'duplicate', 'corroborating');
update public.complaint_group_members
set confidence_score = 0
where confidence_score is null;

alter table public.complaint_group_members
  alter column relationship_type set default 'related';
alter table public.complaint_group_members
  drop constraint if exists complaint_group_members_relationship_type_check;
alter table public.complaint_group_members
  add constraint complaint_group_members_relationship_type_check
  check (relationship_type in ('related', 'duplicate', 'corroborating'));
alter table public.complaint_group_members
  alter column confidence_score set default 0;
alter table public.complaint_group_members
  alter column confidence_score set not null;

-- ---------------------------------------------------------------------------
-- Risk assessments: required score/level from 001 plus Phase 4 metadata
-- ---------------------------------------------------------------------------
update public.risk_assessments
set risk_level = 'low', risk_score = coalesce(risk_score, 0)
where risk_level = 'pending' or risk_score is null;
update public.risk_assessments
set assessed_at = coalesce(assessed_at, created_at, now())
where assessed_at is null;

alter table public.risk_assessments
  drop constraint if exists risk_assessments_risk_level_check;
alter table public.risk_assessments
  alter column risk_level set default 'low';
alter table public.risk_assessments
  add constraint risk_assessments_risk_level_check
  check (risk_level in ('low', 'medium', 'high', 'critical'));
alter table public.risk_assessments
  alter column risk_score set not null;
alter table public.risk_assessments
  alter column assessed_at set default now();
alter table public.risk_assessments
  alter column assessed_at set not null;

-- ---------------------------------------------------------------------------
-- RLS: remove legacy citizen read policies on grouping/risk tables and the
-- unvalidated legacy evidence insert policy. Citizens get AI results through
-- the role-shaped /api/v1/ai/* endpoints, not direct table access.
-- ---------------------------------------------------------------------------
drop policy if exists "complaint_groups_citizen_read_own" on public.complaint_groups;
drop policy if exists "complaint_group_members_citizen_read_own" on public.complaint_group_members;
drop policy if exists "risk_assessments_citizen_read_own" on public.risk_assessments;
drop policy if exists "complaint_evidence_own_insert" on public.complaint_evidence;
drop policy if exists "complaint_evidence_own_read" on public.complaint_evidence;
create policy "complaint_evidence_own_read"
on public.complaint_evidence for select to authenticated
using (
  exists (
    select 1 from public.complaints c
    where c.id = complaint_evidence.complaint_id
      and c.user_id = (select auth.uid())
  )
);

notify pgrst, 'reload schema';

-- 008_phase6_intelligence.sql
-- Phase 6: Road-safety intelligence dashboards, interactive risk map,
-- geographic hotspot analysis, AI recommendations and analytics/reporting.
-- Reconciles the legacy recommendations table in place and adds indexes and
-- RLS policies. Idempotent and safe to re-apply; no existing data is deleted.

-- ---------------------------------------------------------------------------
-- Recommendations: reconcile legacy live schema with Phase 6 management
-- ---------------------------------------------------------------------------
alter table public.recommendations
  add column if not exists risk_discovery_id uuid;
alter table public.recommendations
  add column if not exists risk_category text;
alter table public.recommendations
  add column if not exists expected_safety_benefit text;
alter table public.recommendations
  add column if not exists suggested_priority text not null default 'medium';
alter table public.recommendations
  add column if not exists confidence double precision;
alter table public.recommendations
  add column if not exists limitations jsonb not null default '[]'::jsonb;
alter table public.recommendations
  add column if not exists review_comments text;
alter table public.recommendations
  add column if not exists reviewed_by uuid references public.profiles(id) on delete set null;
alter table public.recommendations
  add column if not exists reviewed_at timestamptz;
alter table public.recommendations
  add column if not exists modified_by uuid references public.profiles(id) on delete set null;
alter table public.recommendations
  add column if not exists modified_at timestamptz;
alter table public.recommendations
  add column if not exists model text;
alter table public.recommendations
  add column if not exists analyzed_at timestamptz;
alter table public.recommendations
  add column if not exists fingerprint text;
alter table public.recommendations
  add column if not exists ai_generated boolean not null default true;

do $$
begin
  if not exists (
    select 1 from pg_constraint where conname = 'recommendations_risk_discovery_id_fkey'
  ) then
    alter table public.recommendations
      add constraint recommendations_risk_discovery_id_fkey
      foreign key (risk_discovery_id) references public.risk_discoveries(id) on delete set null;
  end if;
end $$;

-- Normalize legacy status values before tightening the constraint.
update public.recommendations
set recommendation_status = case recommendation_status
  when 'draft' then 'pending_review'
  when 'review' then 'pending_review'
  when 'pending' then 'pending_review'
  when 'pending_review' then 'pending_review'
  when 'approved' then 'approved'
  when 'in_progress' then 'in_progress'
  when 'implemented' then 'completed'
  when 'completed' then 'completed'
  when 'rejected' then 'rejected'
  else 'pending_review'
end;

-- Normalize priorities and legacy limitations values.
update public.recommendations
set suggested_priority = case lower(coalesce(suggested_priority, 'medium'))
  when 'urgent' then 'critical'
  when 'low' then 'low'
  when 'medium' then 'medium'
  when 'high' then 'high'
  when 'critical' then 'critical'
  else 'medium'
end;
update public.recommendations
set limitations = '[]'::jsonb
where limitations is null or jsonb_typeof(limitations) is distinct from 'array';
update public.recommendations
set supporting_evidence = '{}'::jsonb
where supporting_evidence is null or jsonb_typeof(supporting_evidence) is distinct from 'object';
update public.recommendations
set analyzed_at = coalesce(analyzed_at, created_at);

alter table public.recommendations
  alter column recommendation_status set default 'pending_review';
alter table public.recommendations
  drop constraint if exists recommendations_recommendation_status_check;
alter table public.recommendations
  add constraint recommendations_recommendation_status_check
  check (recommendation_status in (
    'pending_review', 'approved', 'rejected', 'in_progress', 'completed'
  ));
alter table public.recommendations
  drop constraint if exists recommendations_suggested_priority_check;
alter table public.recommendations
  add constraint recommendations_suggested_priority_check
  check (suggested_priority in ('low', 'medium', 'high', 'critical'));
alter table public.recommendations
  drop constraint if exists recommendations_confidence_check;
alter table public.recommendations
  add constraint recommendations_confidence_check
  check (confidence is null or confidence between 0 and 1);
alter table public.recommendations
  drop constraint if exists recommendations_risk_category_check;
alter table public.recommendations
  add constraint recommendations_risk_category_check
  check (
    risk_category is null or risk_category in (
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
  );

-- Prevent duplicate AI recommendations for the same discovery + fingerprint.
create unique index if not exists recommendations_discovery_fingerprint_unique_idx
  on public.recommendations(risk_discovery_id, fingerprint)
  where risk_discovery_id is not null and fingerprint is not null;
create index if not exists recommendations_status_idx
  on public.recommendations(recommendation_status, created_at desc);
create index if not exists recommendations_discovery_idx
  on public.recommendations(risk_discovery_id, created_at desc);
create index if not exists recommendations_priority_idx
  on public.recommendations(suggested_priority, created_at desc);
create index if not exists recommendations_reviewed_by_idx
  on public.recommendations(reviewed_by);
create index if not exists recommendations_category_idx
  on public.recommendations(risk_category);

drop trigger if exists recommendations_updated_at on public.recommendations;
create trigger recommendations_updated_at
before update on public.recommendations
for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Additional geographic and analytical indexes (Phase 6)
-- ---------------------------------------------------------------------------
create index if not exists complaints_created_at_idx
  on public.complaints(created_at desc);
create index if not exists complaints_category_idx
  on public.complaints(category);
create index if not exists complaints_severity_idx
  on public.complaints(severity);
create index if not exists complaint_groups_location_idx
  on public.complaint_groups(latitude, longitude);
create index if not exists risk_discoveries_location_idx
  on public.risk_discoveries(latitude, longitude)
  where latitude is not null and longitude is not null;
create index if not exists risk_discoveries_analytics_idx
  on public.risk_discoveries(created_at desc, risk_category, risk_level);
create index if not exists risk_discoveries_status_updated_idx
  on public.risk_discoveries(discovery_status, updated_at desc);
create index if not exists investigations_created_at_idx
  on public.investigations(created_at desc);
create index if not exists evidence_submissions_created_at_idx
  on public.evidence_submissions(created_at desc);
create index if not exists profiles_role_status_idx
  on public.profiles(role, authority_approval_status);

-- ---------------------------------------------------------------------------
-- RLS for recommendations
-- Authority + admin read all; only approved authority officers may mutate
-- directly. Backend mutations still go through service-role workflow checks.
-- ---------------------------------------------------------------------------
alter table public.recommendations enable row level security;
grant select on public.recommendations to authenticated;
grant all on public.recommendations to service_role;

drop policy if exists "recommendations_authority_manage" on public.recommendations;
drop policy if exists "recommendations_authority_read_all" on public.recommendations;
drop policy if exists "recommendations_citizen_read_own" on public.recommendations;

create policy "recommendations_authority_read_all"
on public.recommendations for select to authenticated
using (public.is_approved_authority());

create policy "recommendations_authority_officer_manage"
on public.recommendations for all to authenticated
using (public.is_approved_authority_officer())
with check (public.is_approved_authority_officer());

-- Ask PostgREST to pick up the new columns/tables/relationships immediately.
notify pgrst, 'reload schema';

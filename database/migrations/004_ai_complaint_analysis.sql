-- 004_ai_complaint_analysis.sql
-- Phase 4: AI complaint analysis, intelligent grouping support and preliminary
-- risk assessments. Idempotent so it can be safely re-applied.

-- ---------------------------------------------------------------------------
-- AI processing jobs
-- ---------------------------------------------------------------------------
create table if not exists public.ai_processing_jobs (
  id uuid primary key default gen_random_uuid(),
  complaint_id uuid not null references public.complaints(id) on delete cascade,
  status text not null default 'pending'
    check (status in ('pending', 'processing', 'completed', 'failed')),
  attempts integer not null default 0,
  error_message text,
  started_at timestamptz,
  completed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (complaint_id)
);

alter table public.ai_processing_jobs
  add column if not exists error_code text;

-- ---------------------------------------------------------------------------
-- Per-complaint AI analysis output (original complaints are never modified)
-- ---------------------------------------------------------------------------
create table if not exists public.complaint_ai_analyses (
  id uuid primary key default gen_random_uuid(),
  complaint_id uuid not null unique references public.complaints(id) on delete cascade,
  status text not null default 'pending'
    check (status in ('pending', 'processing', 'completed', 'failed')),
  text_analysis jsonb not null default '{}'::jsonb,
  image_analyses jsonb not null default '[]'::jsonb,
  embedding double precision[],
  model_metadata jsonb not null default '{}'::jsonb,
  analyzed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.complaint_ai_analyses
  add column if not exists theme_embedding double precision[];
alter table public.complaint_ai_analyses
  add column if not exists error_code text;
alter table public.complaint_ai_analyses
  add column if not exists error_message text;
alter table public.complaint_ai_analyses
  add column if not exists human_review_required boolean not null default false;

-- ---------------------------------------------------------------------------
-- Grouping metadata on existing complaint_groups table
-- ---------------------------------------------------------------------------
alter table public.complaint_groups
  add column if not exists shared_risk_theme text;
alter table public.complaint_groups
  add column if not exists grouping_confidence double precision
  check (grouping_confidence is null or grouping_confidence between 0 and 1);
alter table public.complaint_groups
  add column if not exists grouping_explanation text;
alter table public.complaint_groups
  add column if not exists ai_generated boolean not null default false;

-- Store per-membership grouping evidence (authority-only table via RLS; backend
-- returns only sanitized group information to citizens).
alter table public.complaint_group_members
  add column if not exists grouping_evidence jsonb not null default '{}'::jsonb;

-- One group per complaint prevents accidental duplicate membership across groups.
create unique index if not exists complaint_group_members_one_group_per_complaint_idx
  on public.complaint_group_members(complaint_id);
create index if not exists complaint_groups_ai_generated_idx
  on public.complaint_groups(ai_generated, updated_at desc);

-- ---------------------------------------------------------------------------
-- Risk assessment metadata on existing risk_assessments table
-- ---------------------------------------------------------------------------
alter table public.risk_assessments
  add column if not exists confidence double precision
  check (confidence is null or confidence between 0 and 1);
alter table public.risk_assessments
  add column if not exists missing_information jsonb not null default '[]'::jsonb;
alter table public.risk_assessments
  add column if not exists preliminary boolean not null default true;
alter table public.risk_assessments
  add column if not exists human_review_required boolean not null default true;

-- Required for idempotent upserts on complaint_id (PostgREST on_conflict).
create unique index if not exists risk_assessments_complaint_unique_idx
  on public.risk_assessments(complaint_id);

-- ---------------------------------------------------------------------------
-- Indexes and timestamps
-- ---------------------------------------------------------------------------
create index if not exists ai_jobs_status_created_idx
  on public.ai_processing_jobs(status, created_at);
create index if not exists ai_analysis_status_idx
  on public.complaint_ai_analyses(status);
create index if not exists complaint_groups_updated_at_idx
  on public.complaint_groups(updated_at desc);

drop trigger if exists ai_processing_jobs_updated_at on public.ai_processing_jobs;
create trigger ai_processing_jobs_updated_at
before update on public.ai_processing_jobs
for each row execute function public.set_updated_at();

drop trigger if exists complaint_ai_analyses_updated_at on public.complaint_ai_analyses;
create trigger complaint_ai_analyses_updated_at
before update on public.complaint_ai_analyses
for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- Row-level security
-- ---------------------------------------------------------------------------
alter table public.ai_processing_jobs enable row level security;
alter table public.complaint_ai_analyses enable row level security;

grant select on public.ai_processing_jobs to authenticated;
grant select on public.complaint_ai_analyses to authenticated;

drop policy if exists "AI own complaint analysis read" on public.complaint_ai_analyses;
create policy "AI own complaint analysis read"
on public.complaint_ai_analyses for select to authenticated
using (
  exists (
    select 1 from public.complaints c
    where c.id = complaint_ai_analyses.complaint_id
      and c.user_id = (select auth.uid())
  )
);

drop policy if exists "AI authority analysis read" on public.complaint_ai_analyses;
create policy "AI authority analysis read"
on public.complaint_ai_analyses for select to authenticated
using (public.is_approved_authority());

drop policy if exists "AI admin analysis read" on public.complaint_ai_analyses;
create policy "AI admin analysis read"
on public.complaint_ai_analyses for select to authenticated
using (
  exists (
    select 1 from public.profiles p
    where p.id = (select auth.uid()) and p.role = 'admin'
  )
);

drop policy if exists "AI own job read" on public.ai_processing_jobs;
create policy "AI own job read"
on public.ai_processing_jobs for select to authenticated
using (
  exists (
    select 1 from public.complaints c
    where c.id = ai_processing_jobs.complaint_id
      and c.user_id = (select auth.uid())
  )
);

drop policy if exists "AI authority job read" on public.ai_processing_jobs;
create policy "AI authority job read"
on public.ai_processing_jobs for select to authenticated
using (public.is_approved_authority());

drop policy if exists "AI admin job read" on public.ai_processing_jobs;
create policy "AI admin job read"
on public.ai_processing_jobs for select to authenticated
using (
  exists (
    select 1 from public.profiles p
    where p.id = (select auth.uid()) and p.role = 'admin'
  )
);

-- Ask PostgREST to pick up the new tables/columns immediately.
notify pgrst, 'reload schema';

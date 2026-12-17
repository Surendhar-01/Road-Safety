create extension if not exists "pgcrypto";

create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

create table public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  full_name text,
  email text,
  phone_number text,
  role text not null default 'citizen'
    check (role in ('citizen', 'authority', 'admin')),
  citizen_category text
    check (citizen_category in ('general', 'driver', 'rider', 'pedestrian')),
  profile_image_url text,
  authority_approval_status text not null default 'not_applicable'
    check (authority_approval_status in (
      'not_applicable', 'pending', 'approved', 'rejected'
    )),
  approved_at timestamptz,
  approved_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.complaints (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  title text not null,
  description text not null,
  category text not null,
  observation_type text not null
    check (observation_type in ('public_complaint', 'driver', 'rider', 'pedestrian', 'near_miss')),
  severity text not null check (severity in ('low', 'medium', 'high', 'critical')),
  status text not null default 'submitted'
    check (status in ('submitted', 'under_review', 'verified', 'investigating', 'resolved', 'rejected')),
  latitude double precision check (latitude between -90 and 90),
  longitude double precision check (longitude between -180 and 180),
  address text,
  road_name text,
  observed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.complaint_evidence (
  id uuid primary key default gen_random_uuid(),
  complaint_id uuid not null references public.complaints(id) on delete cascade,
  file_type text not null
    check (file_type in ('jpg', 'jpeg', 'png', 'webp', 'mp3', 'wav', 'mp4')),
  storage_path text not null,
  captured_at timestamptz,
  latitude double precision check (latitude between -90 and 90),
  longitude double precision check (longitude between -180 and 180),
  created_at timestamptz not null default now()
);

create table public.complaint_groups (
  id uuid primary key default gen_random_uuid(),
  group_title text not null,
  group_description text,
  latitude double precision check (latitude between -90 and 90),
  longitude double precision check (longitude between -180 and 180),
  road_segment text,
  group_status text not null default 'active'
    check (group_status in ('active', 'investigating', 'resolved', 'archived')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.complaint_group_members (
  id uuid primary key default gen_random_uuid(),
  complaint_group_id uuid not null references public.complaint_groups(id) on delete cascade,
  complaint_id uuid not null references public.complaints(id) on delete cascade,
  relationship_type text not null default 'related'
    check (relationship_type in ('related', 'duplicate', 'corroborating')),
  confidence_score double precision not null default 0
    check (confidence_score between 0 and 1),
  created_at timestamptz not null default now(),
  unique (complaint_group_id, complaint_id)
);

create table public.risk_assessments (
  id uuid primary key default gen_random_uuid(),
  complaint_id uuid references public.complaints(id) on delete cascade,
  complaint_group_id uuid references public.complaint_groups(id) on delete cascade,
  risk_score double precision not null check (risk_score between 0 and 100),
  risk_level text not null check (risk_level in ('low', 'medium', 'high', 'critical')),
  explanation text,
  supporting_evidence jsonb not null default '{}'::jsonb,
  assessment_model text,
  assessed_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  check (complaint_id is not null or complaint_group_id is not null)
);

create table public.investigations (
  id uuid primary key default gen_random_uuid(),
  complaint_group_id uuid not null references public.complaint_groups(id) on delete cascade,
  title text not null,
  investigation_reason text not null,
  missing_information jsonb not null default '[]'::jsonb,
  investigation_status text not null default 'open'
    check (investigation_status in ('open', 'evidence_requested', 'in_progress', 'closed')),
  assigned_authority_id uuid references public.profiles(id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.evidence_requests (
  id uuid primary key default gen_random_uuid(),
  investigation_id uuid not null references public.investigations(id) on delete cascade,
  requested_by uuid not null references public.profiles(id) on delete restrict,
  target_area_latitude double precision
    check (target_area_latitude between -90 and 90),
  target_area_longitude double precision
    check (target_area_longitude between -180 and 180),
  request_description text not null,
  requested_evidence_type text not null
    check (requested_evidence_type in ('jpg', 'jpeg', 'png', 'webp', 'mp3', 'wav', 'mp4')),
  request_status text not null default 'open'
    check (request_status in ('open', 'partially_fulfilled', 'fulfilled', 'expired', 'cancelled')),
  created_at timestamptz not null default now(),
  expires_at timestamptz
);

create table public.recommendations (
  id uuid primary key default gen_random_uuid(),
  complaint_group_id uuid not null references public.complaint_groups(id) on delete cascade,
  investigation_id uuid references public.investigations(id) on delete set null,
  recommendation_title text not null,
  recommendation_description text not null,
  supporting_evidence jsonb not null default '{}'::jsonb,
  recommendation_status text not null default 'draft'
    check (recommendation_status in ('draft', 'review', 'approved', 'implemented', 'rejected')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index complaints_user_id_idx on public.complaints(user_id);
create index complaints_location_idx on public.complaints(latitude, longitude);
create index complaint_evidence_complaint_id_idx on public.complaint_evidence(complaint_id);
create index complaint_group_members_group_idx on public.complaint_group_members(complaint_group_id);
create index complaint_group_members_complaint_idx on public.complaint_group_members(complaint_id);
create index risk_assessments_complaint_idx on public.risk_assessments(complaint_id);
create index risk_assessments_group_idx on public.risk_assessments(complaint_group_id);
create index investigations_group_idx on public.investigations(complaint_group_id);
create index investigations_authority_idx on public.investigations(assigned_authority_id);
create index evidence_requests_investigation_idx on public.evidence_requests(investigation_id);
create index recommendations_group_idx on public.recommendations(complaint_group_id);

create trigger profiles_updated_at before update on public.profiles
for each row execute function public.set_updated_at();
create trigger complaints_updated_at before update on public.complaints
for each row execute function public.set_updated_at();
create trigger complaint_groups_updated_at before update on public.complaint_groups
for each row execute function public.set_updated_at();
create trigger investigations_updated_at before update on public.investigations
for each row execute function public.set_updated_at();
create trigger recommendations_updated_at before update on public.recommendations
for each row execute function public.set_updated_at();

create or replace function public.prevent_profile_role_change()
returns trigger
language plpgsql
security invoker
set search_path = public
as $$
begin
  if current_setting('request.jwt.claim.role', true) <> 'service_role'
     and new.role is distinct from old.role then
    raise exception 'Only a service role or approved authority mechanism may change profile roles';
  end if;
  return new;
end;
$$;

create trigger protect_profile_role before update on public.profiles
for each row execute function public.prevent_profile_role_change();

create or replace function public.handle_new_auth_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id, full_name, email, phone_number, role)
  values (
    new.id,
    coalesce(new.raw_user_meta_data->>'full_name', ''),
    coalesce(new.email, ''),
    coalesce(new.raw_user_meta_data->>'phone_number', ''),
    'citizen'
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
after insert on auth.users
for each row execute function public.handle_new_auth_user();

create or replace function public.is_approved_authority()
returns boolean
language sql
security definer
set search_path = public
as $$
  select exists (
    select 1
    from public.profiles
    where id = (select auth.uid())
      and role in ('authority', 'admin')
  );
$$;

alter table public.profiles enable row level security;
alter table public.complaints enable row level security;
alter table public.complaint_evidence enable row level security;
alter table public.complaint_groups enable row level security;
alter table public.complaint_group_members enable row level security;
alter table public.risk_assessments enable row level security;
alter table public.investigations enable row level security;
alter table public.evidence_requests enable row level security;
alter table public.recommendations enable row level security;

create policy "Users can read own profile"
on public.profiles for select to authenticated
using ((select auth.uid()) = id);

create policy "Users can insert own profile"
on public.profiles for insert to authenticated
with check ((select auth.uid()) = id and role = 'citizen');

create policy "Users can update own non-role profile fields"
on public.profiles for update to authenticated
using ((select auth.uid()) = id)
with check ((select auth.uid()) = id);

create policy "Approved authority can read profiles"
on public.profiles for select to authenticated
using (public.is_approved_authority());

create policy "Users read own complaints"
on public.complaints for select to authenticated
using ((select auth.uid()) = user_id);

create policy "Users create own complaints"
on public.complaints for insert to authenticated
with check ((select auth.uid()) = user_id);

create policy "Users update own complaints"
on public.complaints for update to authenticated
using ((select auth.uid()) = user_id)
with check ((select auth.uid()) = user_id);

create policy "Users read evidence for own complaints"
on public.complaint_evidence for select to authenticated
using (exists (
  select 1 from public.complaints c
  where c.id = complaint_evidence.complaint_id
    and c.user_id = (select auth.uid())
));

create policy "Users create evidence for own complaints"
on public.complaint_evidence for insert to authenticated
with check (exists (
  select 1 from public.complaints c
  where c.id = complaint_evidence.complaint_id
    and c.user_id = (select auth.uid())
));

create policy "Citizens cannot write risk assessments"
on public.risk_assessments for select to authenticated
using (false);

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'roadsage-evidence',
  'roadsage-evidence',
  false,
  104857600,
  array[
    'image/jpeg', 'image/png', 'image/webp',
    'audio/mpeg', 'audio/wav', 'video/mp4'
  ]
) on conflict (id) do update set
  public = excluded.public,
  file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;

create policy "Own evidence objects are private"
on storage.objects for select to authenticated
using (
  bucket_id = 'roadsage-evidence'
  and (storage.foldername(name))[1] = (select auth.uid())::text
);

create policy "Users upload evidence to their own folder"
on storage.objects for insert to authenticated
with check (
  bucket_id = 'roadsage-evidence'
  and (storage.foldername(name))[1] = (select auth.uid())::text
);

# API documentation

All endpoints except `GET /health` require `Authorization: Bearer <supabase-access-token>`.

## Health

`GET /health`

Returns backend status, application name, API version, and whether Supabase public configuration is available.

## Authentication (`/api/v1/auth`)

- `GET /api/v1/auth/me` — returns the authenticated user and profile.
- `PATCH /api/v1/auth/profile` — updates `full_name` and/or `phone_number` of the caller's profile.
- `GET /api/v1/auth/authority/me` — verifies the caller has an approved authority or admin role.

## Roles (`/api/v1/roles`)

- `POST /api/v1/roles/verify` — body `{ "selected_role": "citizen" | "authority" | "admin" }`. Confirms the selected login role matches the account and, for authorities, that approval status is `approved`. Returns `dashboard` path.

## Complaints (`/api/v1/complaints`)

- `POST /api/v1/complaints` — create a complaint (citizens only). Fields: `title`, `description`, `category`, `severity`, `observation_type`, `latitude`, `longitude`, optional `address`, `road_name`, `observed_at`. Submission returns immediately; Phase 4 AI analysis is scheduled in the background (submission is not delayed).
- `GET /api/v1/complaints/my` — list the caller's complaints (citizens only). Query: `search`, `category`, `status`, `offset`, `limit`.
- `GET /api/v1/complaints` — list all complaints (approved authority/admin). Query: `search`, `category`, `severity`, `status`, `offset`, `limit`.
- `GET /api/v1/complaints/{complaint_id}` — complaint detail (owner, approved authority, or admin).
- `PATCH /api/v1/complaints/{complaint_id}/status` — update status (approved authority/admin). Body: `{ "status": "submitted" | "under_review" | "investigation_required" | "investigating" | "resolved" | "rejected" }`.
- `POST /api/v1/complaints/{complaint_id}/evidence` — record evidence metadata for the caller's complaint (citizens only). `storage_path` must be under `{user_id}/{complaint_id}/`. Adding evidence reschedules AI analysis in the background.
- `GET /api/v1/complaints/{complaint_id}/evidence` — list evidence for a complaint.
- `DELETE /api/v1/complaints/{complaint_id}` — delete the caller's own complaint (citizens only).

## AI analysis (`/api/v1/ai`)

All responses are **preliminary AI output**, never authority-verified. Responses include `labels` (citizen-submitted vs AI-generated preliminary vs not-authority-verified wording) and `preliminary: true` where applicable. Only own complaints are accessible to citizens; approved authority/admin can access all complaints and full AI evidence. No API keys or provider secrets are returned. The admin summary exposes only model names, configured flags, and thresholds.

Complaint-level endpoints (citizen owner, approved authority, or admin):

- `POST /api/v1/ai/analyze-complaint/{complaint_id}` — schedules/queues a background (re)analysis for the complaint. Returns `{ complaint_id, status, scheduled, message }` immediately. Safe to call repeatedly; retries are idempotent (no duplicate groups, memberships, or risk assessments). Validation errors return 400/403/404.
- `GET /api/v1/ai/analysis/{complaint_id}` — analysis status and result. Returns `status` (`pending|processing|completed|failed`), `job` (attempts, timestamps, error code/message), `analysis` (text analysis, image findings, model metadata, human-review flag), `risk_assessment`, `related_group`, `labels`. Citizen responses are sanitized: only their own complaint id appears in `supporting_complaints`, only visual findings tied to their own evidence are shown, other citizens' evidence text and group membership details are withheld. Failed jobs surface `status: "failed"` with safe error codes, never stuck `processing`.
- `GET /api/v1/ai/risk-assessments/{complaint_id}` — latest preliminary risk assessment for the complaint: `risk_score` (0–100), `risk_level` (`low|medium|high|critical`), `explanation`, `confidence`, `missing_information`, `human_review_required`, `factors`, `supporting_complaint_count`, `disclaimer`, `preliminary: true`. Authority/admin also receive `supporting_complaints`, `supporting_image_findings`, and full `supporting_evidence`; citizens receive sanitized versions scoped to their own complaint/evidence. Returns 404 if no assessment exists yet.

Grouping endpoints:

- `GET /api/v1/ai/groups` — list complaint groups. Query: `limit` (1–100), `offset`. Authority/admin receive full group summaries with risk summaries (`max_score`, `average_score`, `highest_level`, `assessments_count`), member counts, explanations, and confidence. Citizens receive only sanitized groups linked to their own complaints (no other citizens' complaint IDs or evidence), including their own memberships.
- `GET /api/v1/ai/groups/{group_id}` — group detail. Authority/admin receive the group, grouping explanation, members with complaint data, AI analyses, per-member grouping evidence, and risk assessments. Citizens may view only groups containing one of their own complaints and receive the sanitized group plus their own complaint memberships; otherwise 403.

Citizen convenience endpoint:

- `GET /api/v1/ai/my-analyses` — the caller's own complaints with AI status, preliminary risk summary, related group summary, and labels. Query: `limit` (1–100). Citizens only (403 otherwise).

Authority/admin endpoints:

- `GET /api/v1/ai/analyses` — list AI analyses with complaint snapshot, status, analysis payload, risk assessment, and related group summary. Query: `status` (`pending|processing|completed|failed`), `limit`, `offset`. Approved authority/admin only. Reviewable only; nothing is auto-verified.

Admin monitoring endpoints (admin only, 403 otherwise):

- `GET /api/v1/ai/jobs` — background AI jobs with status, attempts, error code/message, timestamps, and a complaint snapshot. Query: `status` (`pending|processing|completed|failed`), `limit`, `offset`.
- `GET /api/v1/ai/admin/summary` — job counts by status, total attempts, retried job count, failure-code counts, analysis success/failure/human-review counts, group statistics (total, AI-generated, memberships, multi-member groups, average members), risk counts by level/review flag, and model configuration status (providers, model names, configured booleans, embedding model installed flag, similarity threshold, location radius, service-role configured flag — never key values).

## Risk discoveries (`/api/v1/risks`)

All discoveries are **preliminary AI output** and are never an official road-safety decision. Responses include `labels` and evidence-discipline sections separating citizen-reported observations, AI-detected image findings, AI-inferred potential risks (hypotheses), authority-verified findings, and missing information. Discovery records store the model name and analysis timestamp.

Phase 5 discovery runs automatically (best effort, after Phase 4 processing) for semantic groups with at least two member complaints. Automatic discovery failures never fail the Phase 4 analysis job; authority-triggered calls surface AI failures as 502/503.

- `POST /api/v1/risks/discover` — approved authority officer only. Body `{ "group_id": "<uuid>" }` or `{ "complaint_id": "<uuid>" }`. Creates a risk discovery and an AI-suggested investigation proposal in `pending_review` status with `proposed` audit action and notifications to approved authority officers. Returns `{ risk, created, already_exists, labels }`. Duplicate calls for the same group are idempotent (`created: false`, `already_exists: true`); invalid input returns 400, missing/ineligible group or complaint returns 404/400, AI not configured returns 503, AI failure returns 502 and saves nothing, citizen/admin callers receive 403.
- `GET /api/v1/risks` — list/search discoveries. Query: `search` (title/description/location), `category` (one of the 10 canonical risk categories), `status` (`pending_review|requires_information|investigation_proposed|under_investigation|authority_verified|dismissed`), `risk_level` (`low|medium|high|critical`), `sort` (`newest|oldest|score_desc|score_asc|confidence_desc|confidence_asc`), `limit` (1–100), `offset`. Items include title, category, location, risk score, confidence, supporting complaint count, discovery date, and linked investigation summary. Citizens only see discoveries whose complaint group contains one of their own complaints; authority/admin see all. Invalid filters/sort return 400.
- `GET /api/v1/risks/{risk_id}` — discovery detail with description, explanations, supporting complaint IDs, AI findings, preliminary score/confidence, missing information, related group summary, linked investigation status, and evidence-discipline summary. Authority/admin see full supporting complaints, group members, AI findings, and reasoning. Citizens see only their own supporting complaints, redacted/aggregate evidence discipline, and no other citizens' complaint IDs, evidence, or private identifiers; unrelated citizens receive 403. Unknown discovery returns 404.

## Investigations (`/api/v1/investigations`)

Investigations are authority-managed workflow records created from AI risk discoveries. AI only suggests; nothing becomes active without explicit authority approval. Statuses: `pending_review`, `approved`, `in_progress`, `awaiting_evidence`, `completed`, `rejected`.

- `GET /api/v1/investigations` — list investigations. Query: `status`, `priority` (`low|medium|high|critical`), `assigned_to` (UUID), `search` (title/reason), `limit` (1–100), `offset`. Role-shaped: citizens see only investigations for groups containing their complaints with internal fields hidden; authority/admin see discovery, group, assignee, evidence counts, support evidence, suggestions, actions, etc. as applicable.
- `GET /api/v1/investigations/monitoring` — admin-only (`403` otherwise), read-only monitoring summary: discovery totals by status/category, investigation totals by status/priority, unresolved high-priority investigations, evidence-request and submission totals by status, recent workflow actions, authority activity, and `read_only: true`. Admin accounts have no workflow mutation endpoints.
- `GET /api/v1/investigations/{investigation_id}` — investigation detail. Authority/admin receive discovery/group reasoning, supporting complaints, AI analysis/risk assessment, evidence requests with submissions (including submitter identity, storage path, and short-lived signed URL for authorities/admin), AI evidence-request suggestions, missing information, and the audit trail. Citizens receive only citizen-shaped fields, conclusion/outcome when completed, active evidence requests, their own submissions, and no internal IDs, reasoning, or evidence details; outsiders receive 403.
- `POST /api/v1/investigations/{investigation_id}/approve` — approved authority officer only. Body `{ "reason": "optional text" }`. Transitions `pending_review → approved`, sets `approved_by/approved_at`, records audit action, updates discovery to `under_investigation`, notifies the investigation authority. Only valid from `pending_review`; otherwise 409.
- `POST /api/v1/investigations/{investigation_id}/reject` — approved authority officer only. Body `{ "reason": "required 3–1000 chars" }`. Transitions `pending_review → rejected`, records rejection reason/actor/timestamp and audit action, and sets the discovery to `dismissed`; only valid from `pending_review` (409 otherwise).
- `PATCH /api/v1/investigations/{investigation_id}/assign` — approved authority officer only. Body `{ "assigned_authority_id": "<uuid>" | null }`. Target must have `role = authority` and `authority_approval_status = approved`; invalid target returns 400. Completed/rejected investigations cannot be reassigned (409). Records audit action and notifies the assignee.
- `PATCH /api/v1/investigations/{investigation_id}/status` — approved authority officer only. Body `{ "status": "in_progress|awaiting_evidence|completed", "reason": "optional", "conclusion": "optional" }`. Allowed transitions: `approved → in_progress|awaiting_evidence|completed`; `in_progress|awaiting_evidence → awaiting_evidence|completed` (and `awaiting_evidence → in_progress`). Pending, completed, or rejected investigations reject updates (409). Completing requires a saved conclusion of at least 5 characters, sets `completed_at/completed_by`, updates discovery to `authority_verified`, records audit actions, and notifies affected group citizens and the investigation authority. Other updates notify the investigation authority only.
- `PATCH /api/v1/investigations/{investigation_id}/conclusion` — approved authority officer only. Body `{ "conclusion": "5–5000 chars" }`. Saves/updates the conclusion for approved/active/completed investigations and records `conclusion_recorded`.
- `PATCH /api/v1/investigations/{investigation_id}/submissions/{submission_id}` — approved authority officer only. Body `{ "status": "under_review|accepted|rejected", "review_notes": "optional" }`. Records reviewer/timestamp/notes and audit action; accepting a submission marks its parent evidence request `fulfilled` with `fulfilled_at`. Notifies the submitting citizen.

## Evidence requests (`/api/v1/evidence-requests`)

Evidence requests are published only by approved authority officers. AI may suggest request wording, but never auto-publishes requests. Default expiry is 14 days; maximum is 60 days. Expired requests are marked `expired` and return 410 for citizen detail/submission.

- `POST /api/v1/evidence-requests` — approved authority officer only. Body: `investigation_id`, `requested_evidence_type` (`photo|observation|photo_and_observation|video|audio|multiple`), `request_description` (5–2000 chars), optional `target_area_label`, optional target-area `latitude`/`longitude` (must be provided together), optional `expires_at` (future, ≤60 days ahead; defaults to +14 days). Only allowed when the investigation is `approved`, `in_progress`, or `awaiting_evidence` (409 otherwise). Creates an `open` request, records `evidence_request_published`, and notifies affected group citizens and the investigation authority. Returns `{ evidence_request, labels }`.
- `GET /api/v1/evidence-requests` — list requests. Query: `status` (`open|fulfilled|expired|cancelled`), `investigation_id`, `limit` (1–100), `offset`. Citizens see active `open`, non-expired requests with approximate target coordinates rounded to 3 decimal places, no `requested_by`/`requested_by_name`, and only their own submissions; authority/admin see all requests with request author info and filters. Running expiry sweep happens on requests.
- `GET /api/v1/evidence-requests/{request_id}` — request detail. Citizens receive the citizen-shaped active request and their own submissions (404 if not open, 410 if expired). Authority/admin receive full request details plus all submissions with identity, storage path, and signed URL. Invalid UUID returns 400.
- `POST /api/v1/evidence-requests/{request_id}/submit` — citizens only (authority/admin 403). Body: optional `observation` (≤2000 chars), optional `file_type` + `storage_path`, optional `latitude`/`longitude` pair, and required `consent_given: true`. Must include an observation and/or a stored file. Allowed file types: `jpg|jpeg|png|webp|mp3|wav|mp4`; storage path must start with `{caller_user_id}/evidence-requests/{request_id}/` and match the file extension, with no `..`. Expired requests return 410; non-open requests return 409; missing consent/content or invalid storage/type returns 400. Stores a new `evidence_submissions` row and increments `submission_count` without modifying original complaints; notifies the investigation authority. Returns 201 `{ submission, request, labels }` with the updated count and the caller's submissions, without exposing internal identity/storage path to the citizen.

## Notifications (`/api/v1/notifications`)

In-app notifications are strictly private to the authenticated user. There are no unsolicited mass notifications; recipients are targeted based on workflow events (approved authority officers for new proposals, affected group citizens and investigation authority for evidence requests/status/completion, assigned/investigation authority for submissions/status updates, and the submitting citizen for review results).

- `GET /api/v1/notifications` — the caller's own notifications, newest first. Query: `unread_only` (bool), `notification_type` (`investigation_status|investigation_completed|evidence_request|evidence_submission`), `limit` (1–100), `offset`. Returns `{ notifications, count, unread_count }`; invalid type returns 400.
- `PATCH /api/v1/notifications/{notification_id}/read` — mark one of the caller's notifications read. Unknown ID returns 404; another user's notification returns 403.
- `POST /api/v1/notifications/read-all` — marks all of the caller's unread notifications read. Returns `{ status: "ok", message }`.

Error behavior: invalid UUIDs return 400; invalid status/type/filter values return 400; out-of-range map/hotspot numeric query parameters return 422; invalid/expired bearer tokens return 401; role/ownership violations return 403; unknown records return 404; invalid workflow transitions/duplicates return 400/409; expired evidence requests return 410; database failures return 502; unconfigured AI returns 503. Provider failures in Phase 4 remain recorded asynchronously on the job/analysis with safe error codes (`ai_provider_error`, `invalid_ai_response`, `ai_not_configured`, `embedding_unavailable`, `timeout`, `network_error`, `processing_error`, or `interrupted` for stale jobs recovered at startup).

## Intelligence dashboards (`/api/v1/dashboard`)

All values are computed from real database rows (never dummy statistics); responses include `generated_at` and AI/hotspot/recommendation disclaimers.

- `GET /api/v1/dashboard/authority` — approved authority or admin (read-only for admin); citizens, unapproved/pending authorities 403, anonymous 401. Returns `stats` (`total_complaints`, `total_risk_discoveries`, `high_risk_locations`, `critical_risk_locations`, `pending_investigations`, `active_investigations`, `completed_investigations`, `pending_evidence_requests`, `recommendations_awaiting_review`), `recent_risk_discoveries`, `latest_investigation_updates`, `high_priority_locations`, and `recent_authority_activities` (investigation audit actions plus recommendation reviews/edits, including actor and comment).
- `GET /api/v1/dashboard/admin` — admin only (approved authority receives 403, anonymous 401). Returns platform `stats` (complaints, citizens, authorities, admins, discoveries, hotspots), investigation and recommendation totals/breakdowns, AI processing job/analysis statistics, user management overview, authority activity, discovery/investigation monitoring (including unresolved high-priority investigations), recent profiles/actions, and system health/configuration flags without secrets. Admin is read-only for Phase 6 workflow mutations.

## Risk map and hotspots (`/api/v1/risks`)

Both endpoints require an approved authority or admin account (citizens/pending authorities 403, anonymous 401). Shared filters: `start_date`, `end_date` (`YYYY-MM-DD`, inclusive through the UTC day; `start_date` must be before `end_date`), `location` (case-insensitive substring), `category`, `severity` (`low|medium|high|critical`), `investigation_status`. Invalid filters return 400.

- `GET /api/v1/risks/map` — real stored coordinates only (discoveries fall back to their group coordinates when needed; no geocoding). Returns bounded, paginated markers for `risk_discovery` (color by risk level: green low, yellow medium, orange high, red critical), `complaint` (id, title, category, severity, status, road name, coordinates, timestamps only — no address, description, or citizen identity), `investigation`, `evidence_needed` (open evidence requests / `requires_information` / `awaiting_evidence` / missing evidence), and preliminary `hotspot` markers. Dismissed discoveries are excluded. Supports clustering, filters, popups, and detail navigation in the UI.
- `GET /api/v1/risks/hotspots` — preliminary geographic hotspot detection using DBSCAN with haversine distance over conservative compatible-category families (`pedestrian_and_school`, `road_surface_and_drainage`, `visibility_and_night`, `intersection_and_signage`, `two_wheeler`, `other`). Nearby risks from unrelated families are never combined. Query also accepts `radius_meters` (100–5000, default 750) and `min_samples` (2–10, default 2); out-of-range values return 422. Each hotspot includes centroid coordinates, geographic area, discovery count/IDs, deduplicated supporting complaint count, dominant categories, preliminary level/score/confidence, explanation, investigation findings, time period, `preliminary: true`, `not_officially_confirmed: true`, and a disclaimer. Hotspots are analytical findings, not officially confirmed dangerous zones.

## Recommendations (`/api/v1/recommendations`)

AI recommendations are evidence-based, Pydantic-validated drafts generated with the existing Groq `openai/gpt-oss-120b` service from real discovery, complaint, grouping, AI finding, risk-assessment, investigation, hotspot, and evidence-gap records. They are never auto-approved and never guarantee accident prevention. Responses include `labels` with `disclaimer`, `preliminary`, `no_guarantee`, and `no_official_decision`.

- `POST /api/v1/recommendations/generate` — approved authority officer only (admin, citizen, pending authority 403; anonymous 401). Body `{ "risk_discovery_id": "<uuid>" }` for one discovery or `{ "generate_all": true }` for up to 25 eligible non-dismissed discoveries without recommendations. The model returns 1–5 drafts per discovery, saved as `pending_review` with `ai_generated: true` and null reviewer/modifier. Existing recommendations are returned unchanged (`created: false`, `already_exists: true`) without calling AI; dismissed discovery 400, unknown discovery 404, invalid UUID 400, unconfigured AI 503, AI failure 502 (nothing saved), concurrent duplicates return the existing rows. Batch responses include `checked_discoveries`, `generated_count`, `skipped_count`, `error_count`, `errors`, and `recommendations`.
- `GET /api/v1/recommendations` — approved authority or admin. Query: `status` (`pending_review|approved|rejected|in_progress|completed`), `priority` (`low|medium|high|critical`), `category`, `risk_discovery_id`, `search` (title/description/evidence), `limit` (1–100, default 50), `offset`. Returns shaped items with evidence items, limitations, related discovery/investigation, reviewer/modifier names, status labels, and pagination metadata.
- `GET /api/v1/recommendations/{recommendation_id}` — approved authority or admin; full recommendation detail with evidence, related discovery/investigation, audit trail, and labels. Invalid UUID 400, unknown 404.
- `PATCH /api/v1/recommendations/{recommendation_id}/status` — approved authority officer only (admin/citizen/pending 403). Body `{ "status": "...", "review_comments": "optional" }`. Allowed transitions: `pending_review → approved|rejected`; `approved → in_progress|completed`; `in_progress → completed`; `rejected` and `completed` are terminal. Rejection requires `review_comments` of at least 3 characters. Records `reviewed_by`, `reviewed_at`, `modified_by`, `modified_at`, and optional comment; invalid transitions return 400, unknown 404.
- `PATCH /api/v1/recommendations/{recommendation_id}` — approved authority officer only. Editable fields: `recommendation_title` (min 3 chars), `recommendation_description`, `expected_safety_benefit`, `suggested_priority` (valid priority), `limitations` (non-empty list), `review_comments`. At least one field is required; records `modified_by`/`modified_at`; rejected or completed recommendations cannot be edited; invalid fields/values return 400, unknown 404.

## Analytics and CSV export (`/api/v1/analytics`)

All endpoints require an approved authority or admin account (admin read-only; citizens/pending 403; anonymous 401) and calculate results from real database rows. Shared filters: `start_date`, `end_date` (`YYYY-MM-DD`, inclusive UTC day; `start_date` must be before `end_date`), `location` (substring), `category`, `severity` (`low|medium|high|critical`), `investigation_status`. Invalid filters return 400.

- `GET /api/v1/analytics/complaints` — `summary` (total, resolved, under_review, high_or_critical), `by_category`, `by_severity`, `by_status`, `monthly_trends`, and `filters` echo.
- `GET /api/v1/analytics/risks` — `summary` (total, high/critical risk, authority_verified, hotspot_count, supporting_complaints), `by_risk_level`, `by_category`, `by_status`, `over_time`, `hotspot_distribution` (preliminary hotspot labels with scores/coordinates), `hotspots_preliminary`, and `hotspot_disclaimer`.
- `GET /api/v1/analytics/investigations` — `summary` (total, pending_review, active, completed, rejected, completed_with_conclusion), `by_status`, `by_priority`, `by_category`, and `over_time`.
- `GET /api/v1/analytics/recommendations` — `summary` (total and counts per recommendation status), `by_status`, `by_priority`, `by_category`, and `over_time`.
- `GET /api/v1/analytics/export` — CSV export for authorized users. Query: `dataset` (`complaints|risks|investigations|recommendations|hotspots`, default `complaints`) plus the shared filters. Returns `text/csv; charset=utf-8` with `Content-Disposition: attachment; filename="roadsage-{dataset}-export.csv"`, `Cache-Control: no-store`, and `X-Content-Type-Options: nosniff`. Formula-leading cells are prefixed with `'` to prevent CSV injection. Complaint exports exclude citizen identity, description, and address; dismissed discoveries are excluded from risks/hotspots; unknown dataset or invalid filters return 400.

## Phase 7 boundary

Final deployment/PWA/offline support and production hosting hardening remain out of scope for Phase 6.

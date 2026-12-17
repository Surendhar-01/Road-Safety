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

Error behavior: invalid UUIDs return 400; invalid status filters return 400; invalid/expired bearer tokens return 401; role/ownership violations return 403; unknown complaints/groups/assessments return 404. Provider failures are handled asynchronously and recorded on the job/analysis as `failed` with safe error codes (`ai_provider_error`, `invalid_ai_response`, `ai_not_configured`, `embedding_unavailable`, `timeout`, `network_error`, `processing_error`, or `interrupted` for stale jobs recovered at startup).

## Placeholder modules

- `GET /api/v1/investigations`
- `GET /api/v1/recommendations`

These endpoints return `not_implemented` (Phase 5/6 boundary: no auto investigations, evidence requests, public notifications, automatic recommendations, official verification workflows, or final heatmaps).

# RoadSage

RoadSage is an AI-powered road risk discovery and investigation platform.

## Current status

Implemented:

- Supabase Auth with citizen, authority, and admin roles (`authority` accounts require approval).
- Citizen complaint reporting with GPS/map location, supporting photographs in private storage, filtering, and status tracking.
- Authority/admin report management with status workflow updates.
- Role-aware dashboards with AI complaint analysis panels.
- **Phase 4 — AI analysis, intelligent grouping, and preliminary risk assessment**:
  - Image analysis with OpenAI `gpt-4.1` vision (per-finding structured JSON validated with Pydantic, dark/ambiguous photo guard that refuses to treat darkness alone as proof of a broken streetlight, original images never modified).
  - Complaint text understanding with Groq `openai/gpt-oss-120b` (structured JSON: main issue, category, secondary issues, location references, road users, risk indicators, keywords, summary, shared risk theme, confidence). Original complaints are never modified.
  - Semantic similarity with Sentence Transformers (`sentence-transformers/all-MiniLM-L6-v2`) + cosine similarity, combined with GPS proximity and road-name/segment checks. Grouping requires semantic compatibility *and* geographic/road compatibility; cross-category grouping additionally needs an overlapping risk domain in both AI and citizen categories, and street-lighting complaints stay in the lighting category. A nearby pothole and streetlight (or streetlight and school-crossing group) are therefore not grouped.
  - Complaint groups (`complaint_groups` + `complaint_group_members`) storing confidence, supporting evidence, and human-readable grouping explanations; re-runs/retries are idempotent (no duplicate memberships, groups, or assessments).
  - Preliminary AI risk assessments stored in `risk_assessments` (0–100 score, level `low|medium|high|critical`, explanation, supporting complaints/images, missing information, confidence, review flag). Always marked preliminary and never auto-verified.
  - Background job processing (`ai_processing_jobs`) with statuses `pending|processing|completed|failed`, provider retries/timeouts, stale-job recovery on startup, and safe admin-triggered retries; complaint submission is never blocked by AI processing.
  - Role-shaped `/api/v1/ai/*` APIs and dashboard integrations for Citizen, Authority, and Admin.
  - Privacy/RLS: citizens reach AI results only through role-shaped backend endpoints (own complaints only, no other citizens' private data). Direct table reads for citizens on `complaint_groups`, `complaint_group_members`, and `risk_assessments` are denied by RLS.
- **Phase 5 — hidden road risk discovery and intelligent investigation**:
  - Automatic hidden-risk discovery for semantic complaint groups with at least two members, using Groq `openai/gpt-oss-120b` plus Phase 4 semantic/geographic grouping and risk evidence. Discoveries explain specific cross-complaint connections, separate citizen-reported observations, AI-detected findings, AI-inferred hypotheses, authority-verified findings, and missing information; each records model name, analysis timestamp, preliminary score/confidence, and one of 10 canonical risk categories.
  - AI creates investigation proposals only in `pending_review` status; AI never approves, assigns, rejects complaints, publishes evidence requests, or declares official unsafety. Duplicate discovery/investigation creation is prevented by workflow checks and unique indexes.
  - Authority investigation workbench (`/authority/investigations`): review discoveries/groups/complaints/evidence/AI reasoning/missing information; approve or reject with reason; assign only approved authority officers; start/update statuses; publish evidence requests with optional approximate target area and expiry (default 14 days, max 60); review citizen submissions; record conclusions; view audit trail.
  - Citizen investigations page (`/citizen/investigations`): browse active evidence requests with approximate target areas, submit an optional photo plus short observation with explicit consent, track submission status, and view linked investigations/conclusions. Contributions are stored separately; original complaints are never modified. Expired requests are hidden from active lists and return 410.
  - Risk Discoveries pages for citizens, authorities, and admins (`/citizen/risks`, `/authority/risks`, `/admin/risk`) with search/filter/sort, detail view, related group, supporting complaints/AI findings, evidence discipline, and investigation link; real DB records and empty states.
  - Targeted in-app notifications (`/notifications`) with own-user read controls; no unsolicited mass notifications.
  - Admin read-only investigation monitoring (`/admin/investigations`): discovery/investigation/evidence summaries, authority activity, recent actions, unresolved high-priority investigations; admin cannot mutate workflow or citizen-evidence records.
  - Role-shaped `/api/v1/risks/*`, `/api/v1/investigations/*`, `/api/v1/evidence-requests/*`, and `/api/v1/notifications/*` APIs with JWT verification, approval-aware authority checks, validation, and privacy shaping.

Not implemented yet (Phase 6/7 boundary; `/api/v1/recommendations` remains a placeholder): final AI infrastructure recommendations, advanced analytics, system-wide interactive heatmaps, hotspot visualization, and final deployment/PWA.

## Local development

### Frontend

```powershell
cd frontend
npm install
npm run dev
```

### Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

On Windows machines with Application Control, launch Uvicorn as a module (`python -m uvicorn ...`) rather than via the `.venv\Scripts\uvicorn.exe` shim.

Environment variables (backend `.env`, never exposed to the frontend):

- `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_DATABASE_URL`, `ADMIN_BOOTSTRAP_EMAIL`
- `GROQ_API_KEY`, `GROQ_MODEL=openai/gpt-oss-120b` (text understanding)
- `OPENAI_API_KEY`, `OPENAI_VISION_MODEL=gpt-4.1` (image analysis)
- `AI_SIMILARITY_THRESHOLD=0.72`, `AI_LOCATION_RADIUS_METERS=750` (optional tuning)

See `backend/.env.example`. Frontend variables (`frontend/.env`) must contain only `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, and `VITE_SUPABASE_ANON_KEY`.

Dependency notes for the Python 3.14 Windows development environment:

- `regex==2025.11.3` and `scikit-learn==1.7.2` are pinned because newer compiled wheels are blocked by Windows Application Control.
- `USE_HUB_KERNELS=NO` is set before importing Sentence Transformers so the embedding model runs on standard PyTorch CPU kernels (the optional `kernels` package is not installed).
- The first embedding call downloads/loads `sentence-transformers/all-MiniLM-L6-v2` and is slower than later calls.

### Database

Apply the migrations in order (`database/migrations/`):

1. `001_initial_schema.sql`
2. `002_complaint_workflows.sql`
3. `003_security_hardening.sql`
4. `004_ai_complaint_analysis.sql` — Phase 4 AI tables, columns, indexes, RLS.
5. `005_allow_admin_profile_role.sql` — restores `admin` in `profiles.role` check constraint on databases that drifted.
6. `006_reconcile_phase4_schema.sql` — reconciles legacy live constraints/RLS with the application schema (complaint categories, observation types, evidence file types, group statuses, risk fields, citizen AI read policies).
7. `007_phase5_investigations.sql` — Phase 5 discoveries, investigation/evidence reconciliation, citizen submissions, audit trail, notifications, unique duplicate-prevention indexes, approval-aware workflow RLS.

Helper scripts in `backend/scripts/` (use `SUPABASE_DATABASE_URL` or the service-role key from the backend environment):

- `apply_migration.py` — applies `001_initial_schema.sql` (refuses if tables already exist).
- `apply_phase3_migration.py` — applies `002_complaint_workflows.sql`.
- `apply_security_migration.py` — applies `003_security_hardening.sql`.
- `apply_ai_migration.py` — applies `004_ai_complaint_analysis.sql`.
- `apply_admin_role_migration.py` — applies `005_allow_admin_profile_role.sql`.
- `apply_reconciliation_migration.py` — applies `006_reconcile_phase4_schema.sql`.
- `apply_phase5_migration.py` — applies `007_phase5_investigations.sql` and verifies tables/columns/indexes/policies.
- `repair_rls.py` — repairs authority RLS policies (approval-aware).
- `provision_role_account.py` — creates an approved authority/admin account using the service-role key.

All migrations are idempotent and safe to re-apply.

### Tests

Offline backend suite (mocked Supabase, mocked AI providers incl. invalid JSON/429/timeouts, stdlib `unittest`; 118 tests including Phase 5 discovery, workflow, evidence requests, privacy, expiry, notifications, monitoring and duplicate prevention):

```powershell
cd backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

Live Phase 5 end-to-end workflow verification (starts a real Uvicorn server, creates `[TEST]` users/complaints, exercises real Groq text discovery + real embeddings + real Supabase/RLS/Storage through discovery → proposal → approve/assign/start → evidence request → citizen photo submission → review → expiry → completion → notifications → monitoring, then cleans up all temporary records). Latest run: 11/11 steps passed (including setup), cleanup verified no leftovers; no image was uploaded to complaints, so OpenAI vision was not exercised by this script:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\live_phase5_workflow_test.py
```

Live Phase 4 end-to-end integration test (starts a real Uvicorn server, creates `[TEST]` users/complaints, exercises real Groq text + real embeddings + real Supabase/RLS/Storage, then cleans up all temporary records):

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\live_ai_integration_test.py
```

If the OpenAI account has no credits, the real vision step fails with HTTP 429 `insufficient_quota` (`credit_balance_exhausted`). A test-only variant can exercise the rest of the live pipeline with deterministic stubbed vision responses:

```powershell
.\.venv\Scripts\python.exe scripts\live_ai_integration_test.py --stub-vision
```

`--stub-vision` uses `scripts/live_vision_stub_server.py` and must never be reported as real OpenAI vision verification.

Frontend checks:

```powershell
cd frontend
npx tsc -b --noEmit
npm run lint
npm run build
```

## Known limitations

- **OpenAI vision billing blocker**: the configured OpenAI account currently returns HTTP 429 `insufficient_quota` ("You have no credits remaining"), so real `gpt-4.1` vision analysis has not been verified live. Model metadata (`GET /v1/models/gpt-4.1`) and request construction work; image logic is fully covered by offline mocked tests and the stub-vision live run. Real vision verification remains pending until OpenAI credits are added. Phase 5's live workflow script does not rely on OpenAI vision (citizen contribution photos are stored securely but not sent to OpenAI).
- Phase 6/7 items remain intentionally out of scope: final AI infrastructure recommendations, advanced analytics, system-wide interactive heatmaps, hotspot visualization, and final deployment/PWA.
- First embedding call latency (model load) and Hugging Face unauthenticated-download warning.
- Frontend production build emits a pre-existing bundle-size warning (>500 kB chunk, zod/antd).

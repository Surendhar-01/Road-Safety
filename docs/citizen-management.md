# Citizen Management

The Admin dashboard at `/admin/citizens` reads real citizen profiles and complaint records from Supabase through authenticated FastAPI endpoints. It provides status and registration date filters, name/email/mobile search, sorting, pagination, CSV export, database-backed statistics, profile editing, account suspension/reactivation, secure password reset email initiation, complaint history, and recorded activity history.

## API

All endpoints require a valid Supabase access token and verify the caller's current `profiles.role` is `admin` on the server.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/v1/admin/citizens` | Search, filter, sort, and paginate citizens with report counts |
| GET | `/api/v1/admin/citizens/statistics` | Citizen status, registrations, and complaint totals |
| GET | `/api/v1/admin/citizens/export` | CSV export using current filters |
| GET | `/api/v1/admin/citizens/{id}` | Citizen profile, complaint totals, recent complaints, evidence count |
| PATCH | `/api/v1/admin/citizens/{id}` | Edit full name and mobile number |
| PATCH | `/api/v1/admin/citizens/{id}/status` | Suspend/reactivate and record reason and actor |
| POST | `/api/v1/admin/citizens/{id}/reset-password` | Send Supabase Auth password recovery email |
| GET | `/api/v1/admin/citizens/{id}/complaints` | Paginated complaint history |
| GET | `/api/v1/admin/citizens/{id}/activity` | Paginated citizen activity history |

## Database and security

Migration `database/migrations/011_citizen_management.sql` adds `profiles.account_status` (`active` by default), `profiles.last_login_at`, a unique non-empty phone index, and append-only admin-visible `citizen_activity_logs`. It also adds the `is_active_citizen` RLS helper and narrows direct complaint, evidence metadata, and evidence storage upload policies to active citizens. Existing complaint/evidence rows are retained. Self-service profile updates cannot change account status or login history; the existing role protection continues to prevent role changes.

The shared FastAPI bearer-auth dependency checks the current database account status on each request, invalidating existing sessions at the protected API boundary. Admin routes separately check the caller's role using the current database profile. Password reset sends a recovery email using Supabase Auth and does not access a password or service-role secret from the browser. Browser analytics aggregate counts only; CSV contains profile contact information and is restricted to Admin.

Successful login time is updated when `/api/v1/auth/me` is requested. Citizen activity currently records Admin profile edits, status changes, and reset requests; registration, complaint submissions, and evidence uploads remain discoverable from their source records but are not yet materialized as activity-log entries.

## Deployment and verification

Apply migration `011_citizen_management.sql` to the existing Supabase project before deploying the backend and frontend. The feature uses the existing `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and backend-only `SUPABASE_SERVICE_ROLE_KEY`; no new environment variables are required. Supabase Auth recovery email templates and redirect allow-list must already permit the configured app's reset-password route.

Test results and any environment-specific configuration are recorded in the implementation report after local verification. RLS behavior should be verified against the target Supabase project after applying the migration; this repository environment does not itself prove remote migration state.

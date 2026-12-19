# Database setup

Apply the migrations in order through the Supabase SQL Editor, Supabase CLI, or the helper scripts in `backend/scripts/`:

1. `migrations/001_initial_schema.sql` (`backend/scripts/apply_migration.py`)
2. `migrations/002_complaint_workflows.sql` (`backend/scripts/apply_phase3_migration.py`)
3. `migrations/003_security_hardening.sql` (`backend/scripts/apply_security_migration.py`)
4. `migrations/004_ai_complaint_analysis.sql` (`backend/scripts/apply_ai_migration.py`) — Phase 4 AI tables, columns, indexes, RLS
5. `migrations/005_allow_admin_profile_role.sql` (`backend/scripts/apply_admin_role_migration.py`) — ensures `profiles.role` permits `admin`
6. `migrations/006_reconcile_phase4_schema.sql` (`backend/scripts/apply_reconciliation_migration.py`) — reconciles legacy live constraints and tightens citizen AI/evidence RLS
7. `migrations/007_phase5_investigations.sql` (`backend/scripts/apply_phase5_migration.py`) — Phase 5 discoveries, investigation/evidence reconciliation, evidence submissions, audit trail, notifications, unique duplicate-prevention indexes, approval-aware workflow RLS
8. `migrations/008_phase6_intelligence.sql` (`backend/scripts/apply_phase6_migration.py`) — Phase 6 in-place reconciliation of `recommendations`, recommendation constraints/indexes/RLS, and geographic/analytical indexes
9. `migrations/009_phase6_rls_helpers.sql` (`backend/scripts/apply_phase6_rls_migration.py`) — security-definer `citizen_owns_complaint_group()` helper and corrected citizen read policies on `risk_discoveries` and `investigations`

All migrations are idempotent and safe to re-apply; they reconcile existing rows in place and do not delete application data. Before applying, confirm the target project and never run migrations against a project containing unapproved data changes.

The migrations define profiles, complaints, complaint evidence, complaint groups, complaint-group memberships, risk assessments, complaint AI analyses, AI processing jobs, risk discoveries, investigations, evidence requests, evidence submissions, investigation actions, notifications, and recommendations, plus indexes, updated-at and protection triggers, RLS policies, and the private `roadsage-evidence` storage bucket. See `docs/database.md` for schema and RLS details.

## Demo data

The configured Supabase project can receive clearly labelled `[DEMO]` records for UI, dashboard, map, hotspot, investigation, evidence, recommendation, and notification testing:

```powershell
cd backend
python scripts/seed_demo_data.py --confirm-demo
```

The seeder reuses existing citizen, approved-authority, and admin profiles. It prefers coordinates already stored in Supabase. If no stored coordinate exists, it uses synthetic demo coordinates and labels the data explicitly; it never labels demo data as a real incident or verified danger zone.

Current demo dataset: 6 complaints, 3 complaint groups, 3 risk discoveries, 3 investigations, 2 evidence requests, 3 recommendations (pending_review, approved, completed), 3 notifications, and 1 preliminary hotspot (2 discoveries, 4 supporting complaints, preliminary high risk, score 72.4). Demo recommendation drafts include supporting evidence items so the review UI is populated.

Remove the fixed demo records with:

```powershell
cd backend
python scripts/seed_demo_data.py --remove-demo
```

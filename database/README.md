# Database setup

Apply the migrations in order through the Supabase SQL Editor, Supabase CLI, or the helper scripts in `backend/scripts/`:

1. `migrations/001_initial_schema.sql` (`backend/scripts/apply_migration.py`)
2. `migrations/002_complaint_workflows.sql` (`backend/scripts/apply_phase3_migration.py`)
3. `migrations/003_security_hardening.sql` (`backend/scripts/apply_security_migration.py`)
4. `migrations/004_ai_complaint_analysis.sql` (`backend/scripts/apply_ai_migration.py`) — Phase 4 AI tables, columns, indexes, RLS
5. `migrations/005_allow_admin_profile_role.sql` (`backend/scripts/apply_admin_role_migration.py`) — ensures `profiles.role` permits `admin`
6. `migrations/006_reconcile_phase4_schema.sql` (`backend/scripts/apply_reconciliation_migration.py`) — reconciles legacy live constraints and tightens citizen AI/evidence RLS

All Phase 4 migrations are idempotent and safe to re-apply. Before applying, confirm the target project and never run migrations against a project containing unapproved data changes.

The migrations create eleven application tables (`profiles`, `complaints`, `complaint_evidence`, `complaint_groups`, `complaint_group_members`, `risk_assessments`, `complaint_ai_analyses`, `ai_processing_jobs`, `investigations`, `evidence_requests`, `recommendations`), indexes, updated-at and protection triggers, RLS policies, and the private `roadsage-evidence` storage bucket. See `docs/database.md` for Phase 4 schema and RLS details.

import { useCallback, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  AlertCircle,
  ArrowRight,
  Bot,
  Camera,
  CheckCircle2,
  ClipboardList,
  FileSearch,
  MapPin,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  UserCheck,
  X,
  XCircle,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import { supabase } from '../services/supabase'
import { getErrorMessage } from '../services/api'
import {
  approveInvestigation,
  assignInvestigation,
  createEvidenceRequest,
  getInvestigation,
  getInvestigations,
  recordInvestigationConclusion,
  rejectInvestigation,
  reviewEvidenceSubmission,
  updateInvestigationStatus,
} from '../services/risks'
import type {
  ApprovedAuthorityOfficer,
  EvidenceRequestSuggestion,
  EvidenceRequestType,
  EvidenceSubmission,
  Investigation,
  InvestigationDetailResponse,
  InvestigationListResponse,
  InvestigationStatus,
} from '../types/risks'
import { DEFAULT_RISK_LABELS } from '../types/risks'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { Loading } from '../components/Loading'
import {
  InvestigationStatusBadge,
  PriorityBadge,
  RiskDiscoveryDisclaimer,
  RiskScoreMeter,
} from '../components/risks/RiskUi'
import {
  AuditTrail,
  EvidenceRequestsReviewList,
  InvestigationInsights,
} from '../components/risks/InvestigationContext'
import { formatDateTime, formatPercent } from '../utils/ai'

const STATUS_FILTERS: Array<{ value: string; label: string }> = [
  { value: '', label: 'All statuses' },
  { value: 'pending_review', label: 'Pending Review' },
  { value: 'approved', label: 'Approved' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'awaiting_evidence', label: 'Awaiting Evidence' },
  { value: 'completed', label: 'Completed' },
  { value: 'rejected', label: 'Rejected' },
]

const EVIDENCE_TYPES: Array<{ value: EvidenceRequestType; label: string }> = [
  { value: 'photo', label: 'Photograph' },
  { value: 'observation', label: 'Road-user observation' },
  { value: 'photo_and_observation', label: 'Photograph and observation' },
  { value: 'video', label: 'Video' },
  { value: 'audio', label: 'Audio' },
  { value: 'multiple', label: 'Multiple evidence types' },
]

const ALLOWED_TRANSITIONS: Partial<Record<InvestigationStatus, InvestigationStatus[]>> = {
  approved: ['in_progress', 'awaiting_evidence', 'completed'],
  in_progress: ['awaiting_evidence', 'completed'],
  awaiting_evidence: ['in_progress', 'completed'],
}

const TRANSITION_LABELS: Partial<Record<InvestigationStatus, string>> = {
  in_progress: 'Start investigation',
  awaiting_evidence: 'Mark awaiting evidence',
  completed: 'Complete investigation',
}

function transitionLabel(from: InvestigationStatus, to: InvestigationStatus): string {
  if (to === 'in_progress' && from === 'awaiting_evidence') return 'Resume investigation'
  return TRANSITION_LABELS[to] ?? to.replaceAll('_', ' ')
}

function evidenceTypeLabel(value: string | null | undefined): string {
  return EVIDENCE_TYPES.find((item) => item.value === value)?.label ?? (value || 'Evidence')
}

// ---------------------------------------------------------------------------
// Proposal decision card (pending review only)
// ---------------------------------------------------------------------------
function ProposalDecisionCard({
  busy,
  onApprove,
  onReject,
}: {
  busy: boolean
  onApprove: (reason: string) => Promise<void>
  onReject: (reason: string) => Promise<void>
}) {
  const [approveNote, setApproveNote] = useState('')
  const [rejectReason, setRejectReason] = useState('')
  const [localError, setLocalError] = useState('')

  return (
    <section
      className="rounded-2xl border border-amber-200 bg-white p-4 sm:p-5"
      aria-label="Review AI investigation proposal"
    >
      <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
        <ClipboardList size={16} className="text-amber-600" aria-hidden="true" /> Review investigation
        proposal
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        This proposal was suggested by AI and is not active. An authorised authority officer must
        approve it before any investigation activity or evidence request can begin. Rejecting the
        proposal records your reason and dismisses the linked discovery.
      </p>
      {localError && (
        <p className="mt-2 flex items-start gap-1.5 text-xs font-medium text-red-700" role="alert">
          <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" /> {localError}
        </p>
      )}
      <div className="mt-3 grid gap-4 lg:grid-cols-2">
        <form
          className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-3"
          onSubmit={(event) => {
            event.preventDefault()
            setLocalError('')
            void onApprove(approveNote.trim())
          }}
        >
          <p className="flex items-center gap-1.5 text-sm font-semibold text-emerald-900">
            <CheckCircle2 size={15} aria-hidden="true" /> Approve proposal
          </p>
          <label className="mt-2 block text-xs font-semibold text-slate-700">
            Approval note (optional)
            <textarea
              rows={2}
              maxLength={1000}
              value={approveNote}
              onChange={(event) => setApproveNote(event.target.value)}
              placeholder="Optional context recorded in the audit trail"
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-normal"
            />
          </label>
          <button
            type="submit"
            disabled={busy}
            className="mt-2 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-emerald-600 px-4 text-sm font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-60 sm:w-auto"
          >
            <CheckCircle2 size={16} aria-hidden="true" />
            {busy ? 'Saving decision...' : 'Approve investigation'}
          </button>
        </form>

        <form
          className="rounded-xl border border-red-200 bg-red-50/50 p-3"
          onSubmit={(event) => {
            event.preventDefault()
            setLocalError('')
            const trimmed = rejectReason.trim()
            if (trimmed.length < 3) {
              setLocalError('A rejection reason of at least 3 characters is required.')
              return
            }
            void onReject(trimmed)
          }}
        >
          <p className="flex items-center gap-1.5 text-sm font-semibold text-red-800">
            <XCircle size={15} aria-hidden="true" /> Reject proposal
          </p>
          <label className="mt-2 block text-xs font-semibold text-slate-700">
            Rejection reason (required)
            <textarea
              rows={2}
              maxLength={1000}
              required
              value={rejectReason}
              onChange={(event) => setRejectReason(event.target.value)}
              placeholder="Explain why this investigation proposal is not being taken forward"
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-normal"
            />
          </label>
          <button
            type="submit"
            disabled={busy || rejectReason.trim().length < 3}
            className="mt-2 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-red-600 px-4 text-sm font-semibold text-white hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-60 sm:w-auto"
          >
            <XCircle size={16} aria-hidden="true" />
            Reject proposal
          </button>
        </form>
      </div>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Assignment card
// ---------------------------------------------------------------------------
function AssignmentCard({
  investigation,
  busy,
  onAssign,
}: {
  investigation: InvestigationDetailResponse['investigation']
  busy: boolean
  onAssign: (officerId: string | null) => Promise<void>
}) {
  const [authorities, setAuthorities] = useState<ApprovedAuthorityOfficer[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [selectedOfficer, setSelectedOfficer] = useState('')
  const [localError, setLocalError] = useState('')

  useEffect(() => {
    let cancelled = false
    async function loadAuthorities() {
      if (!supabase) {
        setLoadError('Assignment list is unavailable because Supabase is not configured.')
        setLoading(false)
        return
      }
      setLoading(true)
      try {
        const { data, error } = await supabase
          .from('profiles')
          .select('id, full_name, email')
          .eq('role', 'authority')
          .eq('authority_approval_status', 'approved')
          .order('full_name', { ascending: true })
        if (cancelled) return
        if (error) throw error
        setAuthorities((data ?? []) as ApprovedAuthorityOfficer[])
        setLoadError('')
      } catch (requestError: unknown) {
        if (cancelled) return
        setLoadError(
          requestError instanceof Error
            ? requestError.message
            : 'Could not load approved authority officers.',
        )
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    void loadAuthorities()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    setSelectedOfficer(investigation.assigned_authority_id ?? '')
  }, [investigation.id, investigation.assigned_authority_id])

  const isFinal =
    investigation.investigation_status === 'completed' ||
    investigation.investigation_status === 'rejected'
  const currentAssigned = investigation.assigned_authority
  const options: ApprovedAuthorityOfficer[] = [...authorities]
  if (
    currentAssigned?.id &&
    !options.some((item) => item.id === currentAssigned.id)
  ) {
    options.unshift({
      id: currentAssigned.id,
      full_name: currentAssigned.full_name,
      email: null,
    })
  }

  const saveAssignment = async (event: React.FormEvent) => {
    event.preventDefault()
    setLocalError('')
    if (isFinal) {
      setLocalError('Completed or rejected investigations cannot be reassigned.')
      return
    }
    const target = selectedOfficer || null
    if (target === (investigation.assigned_authority_id ?? null)) {
      setLocalError('Select a different officer or clear the assignment first.')
      return
    }
    await onAssign(target)
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5" aria-label="Assign investigation">
      <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
        <UserCheck size={16} className="text-blue-600" aria-hidden="true" /> Assigned authority officer
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        Only approved authority officers can be assigned. The assigned officer receives targeted
        notifications for this investigation.
      </p>
      {currentAssigned?.full_name && (
        <p className="mt-2 text-xs text-slate-600">
          Currently assigned:{' '}
          <strong className="text-slate-800">{currentAssigned.full_name}</strong>
        </p>
      )}
      {loadError && (
        <p className="mt-2 text-xs text-amber-800">
          {loadError} You can still keep the current assignment.
        </p>
      )}
      {localError && (
        <p className="mt-2 text-xs font-medium text-red-700" role="alert">
          {localError}
        </p>
      )}
      <form onSubmit={saveAssignment} className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
        <label className="min-w-0 flex-1 text-xs font-semibold text-slate-700">
          Approved authority officer
          <select
            aria-label="Assign to approved authority officer"
            disabled={loading || isFinal}
            value={selectedOfficer}
            onChange={(event) => setSelectedOfficer(event.target.value)}
            className="mt-1 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal disabled:bg-slate-50 disabled:text-slate-400"
          >
            <option value="">
              {loading ? 'Loading approved officers...' : 'Unassigned'}
            </option>
            {options.map((officer) => (
              <option key={officer.id} value={officer.id}>
                {officer.full_name || 'Authority officer'}
                {officer.id === investigation.assigned_authority_id ? ' (current)' : ''}
              </option>
            ))}
          </select>
        </label>
        <button
          type="submit"
          disabled={busy || isFinal || loading}
          className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {busy ? 'Assigning...' : 'Save assignment'}
        </button>
      </form>
      {isFinal && (
        <p className="mt-2 text-xs text-slate-400">
          Assignment is locked for completed or rejected investigations.
        </p>
      )}
    </section>
  )
}

// ---------------------------------------------------------------------------
// Status + conclusion card
// ---------------------------------------------------------------------------
function StatusWorkflowCard({
  investigation,
  busy,
  onUpdateStatus,
  onSaveConclusion,
}: {
  investigation: InvestigationDetailResponse['investigation']
  busy: boolean
  onUpdateStatus: (status: InvestigationStatus, reason: string, conclusion: string) => Promise<void>
  onSaveConclusion: (conclusion: string) => Promise<void>
}) {
  const status = investigation.investigation_status
  const [conclusion, setConclusion] = useState(investigation.conclusion ?? '')
  const [statusNote, setStatusNote] = useState('')
  const [localError, setLocalError] = useState('')

  useEffect(() => {
    setConclusion(investigation.conclusion ?? '')
  }, [investigation.id, investigation.conclusion])

  const transitions = ALLOWED_TRANSITIONS[status] ?? []
  const canRecordConclusion =
    status === 'approved' ||
    status === 'in_progress' ||
    status === 'awaiting_evidence' ||
    status === 'completed'

  const updateStatus = async (target: InvestigationStatus) => {
    setLocalError('')
    const trimmedConclusion = conclusion.trim()
    if (target === 'completed' && trimmedConclusion.length < 5) {
      setLocalError('Record a conclusion of at least 5 characters before completing the investigation.')
      return
    }
    await onUpdateStatus(target, statusNote.trim(), trimmedConclusion)
  }

  const saveConclusion = async () => {
    setLocalError('')
    const trimmed = conclusion.trim()
    if (trimmed.length < 5) {
      setLocalError('Conclusion must be at least 5 characters.')
      return
    }
    await onSaveConclusion(trimmed)
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5" aria-label="Update investigation status">
      <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
        <FileSearch size={16} className="text-blue-600" aria-hidden="true" /> Investigation status
        &amp; conclusion
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        Record the authority&apos;s own findings and conclusion. Completing an investigation marks the
        linked risk discovery as authority-verified and notifies affected citizens.
      </p>
      {investigation.started_at && (
        <p className="mt-1 text-xs text-slate-500">Started {formatDateTime(investigation.started_at)}</p>
      )}
      {localError && (
        <p className="mt-2 text-xs font-medium text-red-700" role="alert">
          {localError}
        </p>
      )}
      {investigation.rejection_reason && (
        <p className="mt-2 rounded-lg border border-red-200 bg-red-50 p-2 text-xs text-red-700">
          <strong>Rejection reason:</strong> {investigation.rejection_reason}
        </p>
      )}

      {canRecordConclusion && (
        <div className="mt-3">
          <label className="block text-xs font-semibold text-slate-700">
            Authority conclusion / findings
            <textarea
              rows={4}
              maxLength={5000}
              value={conclusion}
              onChange={(event) => setConclusion(event.target.value)}
              placeholder="Record what was inspected or verified and the authority's conclusion (required to complete)."
              className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm font-normal"
            />
          </label>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void saveConclusion()}
              disabled={busy || conclusion.trim().length < 5}
              className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
            >
              Save conclusion
            </button>
            <span className="text-xs text-slate-500">
              {investigation.conclusion ? 'A saved conclusion exists.' : 'No conclusion saved yet.'}
            </span>
          </div>
        </div>
      )}

      {transitions.length > 0 && (
        <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-3">
          <label className="block text-xs font-semibold text-slate-700">
            Status note for the audit trail (optional)
            <input
              type="text"
              maxLength={1000}
              value={statusNote}
              onChange={(event) => setStatusNote(event.target.value)}
              placeholder="Optional context for the status change"
              className="mt-1 min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal"
            />
          </label>
          <p className="mt-3 text-xs font-semibold text-slate-600">Available next statuses</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {transitions.map((target) => (
              <button
                key={target}
                type="button"
                onClick={() => void updateStatus(target)}
                disabled={busy}
                className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-60 ${
                  target === 'completed'
                    ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                    : 'border border-blue-200 bg-white text-blue-700 hover:bg-blue-50'
                }`}
              >
                <ArrowRight size={15} aria-hidden="true" />
                {busy ? 'Updating...' : transitionLabel(status, target)}
              </button>
            ))}
          </div>
          {transitions.includes('completed') && conclusion.trim().length < 5 && (
            <p className="mt-2 text-xs text-amber-800">
              Completing the investigation requires a conclusion of at least 5 characters.
            </p>
          )}
        </div>
      )}
    </section>
  )
}

// ---------------------------------------------------------------------------
// Publish evidence request card
// ---------------------------------------------------------------------------
function PublishEvidenceRequestCard({
  detail,
  busy,
  onPublish,
}: {
  detail: InvestigationDetailResponse
  busy: boolean
  onPublish: (payload: {
    requested_evidence_type: string
    request_description: string
    target_area_label?: string
    expires_at?: string
  }) => Promise<boolean>
}) {
  const investigation = detail.investigation
  const suggestions: EvidenceRequestSuggestion[] =
    investigation.evidence_request_suggestions ?? []
  const defaultLabel =
    detail.risk_discovery?.location_label ||
    detail.complaint_group?.road_segment ||
    ''
  const [evidenceType, setEvidenceType] = useState<string>('photo_and_observation')
  const [description, setDescription] = useState('')
  const [targetAreaLabel, setTargetAreaLabel] = useState(defaultLabel)
  const [expiryDays, setExpiryDays] = useState('14')
  const [localError, setLocalError] = useState('')

  useEffect(() => {
    setTargetAreaLabel((current) => current || defaultLabel)
  }, [defaultLabel])

  const applySuggestion = (suggestion: EvidenceRequestSuggestion) => {
    const type = EVIDENCE_TYPES.some((item) => item.value === suggestion.requested_evidence_type)
      ? suggestion.requested_evidence_type
      : 'photo_and_observation'
    setEvidenceType(type)
    setDescription(suggestion.description ?? '')
    setTargetAreaLabel(suggestion.target_area_label || defaultLabel)
    setLocalError('')
  }

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setLocalError('')
    const trimmedDescription = description.trim()
    if (trimmedDescription.length < 5) {
      setLocalError('Describe the evidence requested in at least 5 characters.')
      return
    }
    const days = Number(expiryDays)
    if (!Number.isInteger(days) || days < 1 || days > 60) {
      setLocalError('Expiry must be between 1 and 60 days from now.')
      return
    }
    const expiresAt = new Date(Date.now() + days * 24 * 60 * 60 * 1000).toISOString()
    const created = await onPublish({
      requested_evidence_type: evidenceType,
      request_description: trimmedDescription,
      target_area_label: targetAreaLabel.trim() || undefined,
      expires_at: expiresAt,
    })
    if (created) {
      setDescription('')
      setExpiryDays('14')
    }
  }

  return (
    <section className="rounded-2xl border border-blue-200 bg-white p-4 sm:p-5" aria-label="Publish evidence request">
      <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
        <Camera size={16} className="text-blue-600" aria-hidden="true" /> Request additional evidence
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        Only an authorised authority officer can publish an evidence request. Publishing notifies
        citizens linked to the related complaint group; contributing is always voluntary. AI
        suggestions below are optional starting points and are never published automatically.
      </p>

      {suggestions.length > 0 && (
        <div className="mt-3 space-y-2">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-violet-900">
            <Bot size={14} aria-hidden="true" /> AI-suggested evidence requests (not published)
          </p>
          {suggestions.map((suggestion, index) => (
            <article
              key={`${suggestion.requested_evidence_type}-${index}`}
              className="rounded-xl border border-violet-100 bg-violet-50/50 p-3"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="text-xs font-semibold text-slate-800">
                    {evidenceTypeLabel(suggestion.requested_evidence_type)}
                  </p>
                  {suggestion.target_area_label && (
                    <p className="mt-0.5 flex items-center gap-1 text-[11px] text-slate-500">
                      <MapPin size={11} aria-hidden="true" /> {suggestion.target_area_label}
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => applySuggestion(suggestion)}
                  className="min-h-9 rounded-lg border border-violet-200 bg-white px-3 text-xs font-semibold text-violet-800 hover:bg-violet-50"
                >
                  Apply suggestion
                </button>
              </div>
              {suggestion.description && (
                <p className="mt-1.5 text-sm text-slate-700">{suggestion.description}</p>
              )}
              {suggestion.rationale && (
                <p className="mt-1 text-xs text-violet-800">Rationale: {suggestion.rationale}</p>
              )}
            </article>
          ))}
        </div>
      )}

      <form onSubmit={submit} className="mt-4 space-y-3">
        {localError && (
          <p className="flex items-start gap-1.5 text-xs font-medium text-red-700" role="alert">
            <AlertCircle size={14} className="mt-0.5 shrink-0" aria-hidden="true" /> {localError}
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-xs font-semibold text-slate-700">
            Evidence type
            <select
              aria-label="Requested evidence type"
              value={evidenceType}
              onChange={(event) => setEvidenceType(event.target.value)}
              className="mt-1 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal"
            >
              {EVIDENCE_TYPES.map((type) => (
                <option key={type.value} value={type.value}>
                  {type.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-700">
            Expires in (days, max 60)
            <input
              type="number"
              min={1}
              max={60}
              step={1}
              aria-label="Expiry in days"
              value={expiryDays}
              onChange={(event) => setExpiryDays(event.target.value)}
              className="mt-1 min-h-11 w-full rounded-xl border border-slate-300 px-3 text-sm font-normal"
            />
          </label>
        </div>
        <label className="block text-xs font-semibold text-slate-700">
          What should citizens provide? (at least 5 characters)
          <textarea
            rows={3}
            maxLength={2000}
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Example: Share a clear daytime photo of the intersection showing the faded crossing markings."
            className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm font-normal"
          />
        </label>
        <label className="block text-xs font-semibold text-slate-700">
          Approximate target area label (optional)
          <input
            type="text"
            maxLength={300}
            value={targetAreaLabel}
            onChange={(event) => setTargetAreaLabel(event.target.value)}
            placeholder="Area label shown to citizens"
            className="mt-1 min-h-11 w-full rounded-xl border border-slate-300 px-3 text-sm font-normal"
          />
        </label>
        <p className="text-xs text-slate-500">
          The approximate target coordinates come from the linked discovery or complaint group and are
          shown rounded to citizens. Expired requests stop accepting submissions automatically.
        </p>
        <button
          type="submit"
          disabled={busy}
          className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <Send size={15} aria-hidden="true" />
          {busy ? 'Publishing...' : 'Publish evidence request'}
        </button>
      </form>
    </section>
  )
}

// ---------------------------------------------------------------------------
// Detail workbench modal
// ---------------------------------------------------------------------------
function InvestigationWorkbench({
  investigationId,
  token,
  onClose,
  onChanged,
}: {
  investigationId: string
  token: string
  onClose: () => void
  onChanged: () => void
}) {
  const [detail, setDetail] = useState<InvestigationDetailResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [actionError, setActionError] = useState('')
  const [busyAction, setBusyAction] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    getInvestigation(token, investigationId)
      .then((result) => {
        if (cancelled) return
        setDetail(result)
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load the investigation.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, investigationId, refreshKey])

  useEffect(() => {
    setNotice('')
    setActionError('')
    setDetail(null)
  }, [investigationId])

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  const runAction = useCallback(
    async (key: string, action: () => Promise<unknown>, successMessage: string) => {
      if (busyAction) return
      setBusyAction(key)
      setActionError('')
      setNotice('')
      try {
        await action()
        setNotice(successMessage)
        setRefreshKey((value) => value + 1)
        onChanged()
      } catch (requestError: unknown) {
        setActionError(
          getErrorMessage(requestError, 'The requested workflow action could not be completed.'),
        )
      } finally {
        setBusyAction('')
      }
    },
    [busyAction, onChanged],
  )

  const investigation = detail?.investigation
  const labels = detail?.labels ?? DEFAULT_RISK_LABELS
  const status = investigation?.investigation_status
  const canPublishRequest =
    status === 'approved' || status === 'in_progress' || status === 'awaiting_evidence'
  const busySubmissionId = busyAction.startsWith('review:') ? busyAction.slice(7) : null

  return (
    <div
      className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-slate-950/50 p-2 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="Investigation workflow details"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="my-2 w-full max-w-5xl rounded-2xl border border-slate-200 bg-slate-50 shadow-xl sm:my-4">
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 rounded-t-2xl border-b border-slate-200 bg-white px-4 py-4 sm:px-5">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Authority investigation
            </p>
            <h2 className="mt-0.5 break-words text-lg font-bold text-slate-950">
              {investigation?.title || 'Loading investigation...'}
            </h2>
            {investigation && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <InvestigationStatusBadge status={investigation.investigation_status} />
                <PriorityBadge priority={investigation.priority} />
                {investigation.ai_suggested && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs font-medium text-violet-800">
                    <Bot size={12} aria-hidden="true" /> AI-suggested proposal
                  </span>
                )}
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close investigation details"
            className="flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50"
          >
            <X size={18} />
          </button>
        </div>

        <div className="space-y-4 p-3 sm:p-5">
          {loading && !detail && <Loading label="Loading investigation workflow..." />}
          {error && <ErrorState message={error} />}
          {actionError && <ErrorState message={actionError} />}
          {notice && (
            <p
              className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm font-medium text-emerald-800"
              role="status"
            >
              {notice}
            </p>
          )}

          {detail && investigation && (
            <>
              <RiskDiscoveryDisclaimer labels={labels} />

              {status === 'pending_review' && (
                <ProposalDecisionCard
                  busy={busyAction === 'decision'}
                  onApprove={(reason) =>
                    runAction(
                      'decision',
                      () => approveInvestigation(token, investigation.id, reason || undefined),
                      'Investigation approved. You can now assign an officer and begin the workflow.',
                    )
                  }
                  onReject={(reason) =>
                    runAction(
                      'decision',
                      () => rejectInvestigation(token, investigation.id, reason),
                      'Investigation proposal rejected and linked discovery dismissed.',
                    )
                  }
                />
              )}

              {status !== 'pending_review' && (
                <div className="grid gap-4 xl:grid-cols-2">
                  <StatusWorkflowCard
                    investigation={investigation}
                    busy={busyAction === 'status' || busyAction === 'conclusion'}
                    onUpdateStatus={(target, reason, conclusion) =>
                      runAction(
                        'status',
                        () =>
                          updateInvestigationStatus(token, investigation.id, {
                            status: target,
                            reason: reason || undefined,
                            conclusion: target === 'completed' ? conclusion : undefined,
                          }),
                        target === 'completed'
                          ? 'Investigation completed and conclusion recorded. Affected citizens were notified.'
                          : `Investigation status updated to ${target.replaceAll('_', ' ')}.`,
                      )
                    }
                    onSaveConclusion={(conclusion) =>
                      runAction(
                        'conclusion',
                        () => recordInvestigationConclusion(token, investigation.id, conclusion),
                        'Conclusion saved to the investigation and audit trail.',
                      )
                    }
                  />
                  <div className="space-y-4">
                    <AssignmentCard
                      investigation={investigation}
                      busy={busyAction === 'assign'}
                      onAssign={(officerId) =>
                        runAction(
                          'assign',
                          () => assignInvestigation(token, investigation.id, officerId),
                          officerId
                            ? 'Investigation assigned. The assigned officer was notified.'
                            : 'Investigation unassigned.',
                        )
                      }
                    />
                    {detail.risk_discovery && (
                      <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
                        <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                          <ShieldAlert size={16} className="text-violet-600" aria-hidden="true" /> Linked
                          risk discovery
                        </h3>
                        <p className="mt-1 text-sm font-semibold text-slate-800">
                          {detail.risk_discovery.title}
                        </p>
                        {detail.risk_discovery.risk_category && (
                          <p className="mt-0.5 text-xs text-slate-500">
                            {detail.risk_discovery.risk_category}
                            {detail.risk_discovery.location_label
                              ? ` · ${detail.risk_discovery.location_label}`
                              : ''}
                          </p>
                        )}
                        <div className="mt-3">
                          <RiskScoreMeter
                            score={detail.risk_discovery.risk_score}
                            confidence={detail.risk_discovery.confidence}
                          />
                        </div>
                        <p className="mt-2 text-xs text-slate-500">
                          {detail.risk_discovery.supporting_complaint_count} supporting complaint
                          {detail.risk_discovery.supporting_complaint_count === 1 ? '' : 's'}
                          {detail.risk_discovery.model
                            ? ` · Model: ${detail.risk_discovery.model}`
                            : ''}
                          {detail.risk_discovery.analyzed_at
                            ? ` · Analyzed ${formatDateTime(detail.risk_discovery.analyzed_at)}`
                            : ''}
                        </p>
                        {detail.risk_discovery.relationship_explanation && (
                          <p className="mt-2 rounded-lg border border-violet-100 bg-violet-50/50 p-2 text-xs text-slate-700">
                            <strong>Cross-complaint connection:</strong>{' '}
                            {detail.risk_discovery.relationship_explanation}
                          </p>
                        )}
                      </section>
                    )}
                  </div>
                </div>
              )}

              {status === 'pending_review' && (
                <AssignmentCard
                  investigation={investigation}
                  busy={busyAction === 'assign'}
                  onAssign={(officerId) =>
                    runAction(
                      'assign',
                      () => assignInvestigation(token, investigation.id, officerId),
                      officerId
                        ? 'Investigation assigned. The assigned officer was notified.'
                        : 'Investigation unassigned.',
                    )
                  }
                />
              )}

              <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5" aria-label="Evidence requests and submissions">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                      <Camera size={16} className="text-blue-600" aria-hidden="true" /> Evidence requests
                      &amp; citizen submissions
                    </h3>
                    <p className="mt-1 text-xs text-slate-500">
                      Published requests and voluntarily contributed evidence. Review each submission
                      with a decision and optional note shared with the contributor.
                    </p>
                  </div>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                    {detail.evidence_requests.length} request
                    {detail.evidence_requests.length === 1 ? '' : 's'} · {detail.submissions.length}{' '}
                    submission{detail.submissions.length === 1 ? '' : 's'}
                  </span>
                </div>

                <div className="mt-3">
                  <EvidenceRequestsReviewList
                    requests={detail.evidence_requests}
                    canReview
                    busySubmissionId={busySubmissionId}
                    onReview={(submission: EvidenceSubmission, payload) =>
                      runAction(
                        `review:${submission.id}`,
                        () =>
                          reviewEvidenceSubmission(token, investigation.id, submission.id, payload),
                        payload.status === 'accepted'
                          ? 'Submission accepted. The linked evidence request is now fulfilled.'
                          : `Submission marked as ${payload.status.replaceAll('_', ' ')}.`,
                      )
                    }
                  />
                </div>

                {canPublishRequest && (
                  <div className="mt-4 border-t border-slate-200 pt-4">
                    <PublishEvidenceRequestCard
                      detail={detail}
                      busy={busyAction === 'publish'}
                      onPublish={async (payload) => {
                        if (busyAction) return false
                        setBusyAction('publish')
                        setActionError('')
                        setNotice('')
                        try {
                          const created = await createEvidenceRequest(token, {
                            investigation_id: investigation.id,
                            ...payload,
                          })
                          setNotice(
                            `Evidence request "${created.evidence_request.requested_evidence_type_label}" published. Citizens linked to the complaint group were notified.`,
                          )
                          setRefreshKey((value) => value + 1)
                          onChanged()
                          return true
                        } catch (requestError: unknown) {
                          setActionError(
                            getErrorMessage(requestError, 'Could not publish the evidence request.'),
                          )
                          return false
                        } finally {
                          setBusyAction('')
                        }
                      }}
                    />
                  </div>
                )}
                {!canPublishRequest && status !== 'pending_review' && status !== 'rejected' && (
                  <p className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">
                    Evidence requests can only be published for approved or active investigations.
                  </p>
                )}
                {status === 'pending_review' && (
                  <p className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-500">
                    Approve the proposal before assigning an officer, starting the investigation or
                    publishing an evidence request.
                  </p>
                )}
              </section>

              <InvestigationInsights detail={detail} />
              <AuditTrail actions={detail.actions} />
            </>
          )}
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// List page
// ---------------------------------------------------------------------------
function authorityListLabel(item: Investigation): string {
  if (item.assigned_authority?.full_name) return item.assigned_authority.full_name
  return 'Unassigned'
}

export function AuthorityInvestigationsPage() {
  const { session } = useAuth()
  const token = session?.access_token
  const [searchParams, setSearchParams] = useSearchParams()
  const focusParam = searchParams.get('focus')
  const [searchInput, setSearchInput] = useState('')
  const debouncedSearch = useDebouncedValue(searchInput, 350)
  const [statusFilter, setStatusFilter] = useState(() => searchParams.get('status') ?? '')
  const [priorityFilter, setPriorityFilter] = useState('')
  const [data, setData] = useState<InvestigationListResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [selectedId, setSelectedId] = useState<string | null>(focusParam)

  useEffect(() => {
    if (focusParam) setSelectedId(focusParam)
  }, [focusParam])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    getInvestigations(token, {
      limit: 100,
      search: debouncedSearch.trim() || undefined,
      status: statusFilter || undefined,
      priority: priorityFilter || undefined,
    })
      .then((result) => {
        if (cancelled) return
        setData(result)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load investigations.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, debouncedSearch, statusFilter, priorityFilter, refreshKey])

  const openInvestigation = (id: string) => {
    setSelectedId(id)
    const next = new URLSearchParams(searchParams)
    next.set('focus', id)
    setSearchParams(next, { replace: true })
  }

  const closeInvestigation = useCallback(() => {
    setSelectedId(null)
    const next = new URLSearchParams(searchParams)
    next.delete('focus')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams])

  const items = data?.investigations ?? []
  const hasFilters = Boolean(searchInput.trim() || statusFilter || priorityFilter)
  const clearFilters = () => {
    setSearchInput('')
    setStatusFilter('')
    setPriorityFilter('')
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">Authority</p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <Search size={24} className="text-blue-600" aria-hidden="true" /> Risk investigations
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">
            Review AI-suggested investigation proposals, assign approved authority officers, manage
            investigations, publish evidence requests and record authority conclusions. AI suggests
            only — authority approval is required before any investigation becomes active.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setRefreshKey((value) => value + 1)}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh
          </button>
        </div>
      </div>

      <RiskDiscoveryDisclaimer labels={data?.labels ?? DEFAULT_RISK_LABELS} />

      <section className="rounded-2xl border border-slate-200 bg-white p-4" aria-label="Search and filter investigations">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="relative text-xs font-semibold text-slate-600">
            Search
            <Search
              size={16}
              className="pointer-events-none absolute left-3 top-[34px] text-slate-400"
              aria-hidden="true"
            />
            <input
              type="search"
              aria-label="Search investigations"
              placeholder="Search title or AI reasoning"
              className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 pl-9 pr-3 text-sm font-normal"
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
            />
          </label>
          <label className="text-xs font-semibold text-slate-600">
            Status
            <select
              aria-label="Filter by investigation status"
              className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              {STATUS_FILTERS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-600">
            Priority
            <select
              aria-label="Filter by priority"
              className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal"
              value={priorityFilter}
              onChange={(event) => setPriorityFilter(event.target.value)}
            >
              <option value="">All priorities</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
          </label>
          <div className="flex items-end gap-2">
            {hasFilters && (
              <button
                type="button"
                onClick={clearFilters}
                className="min-h-11 rounded-xl border border-slate-300 px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
              >
                Clear filters
              </button>
            )}
            <p className="ml-auto pb-2 text-xs text-slate-500" role="status">
              {loading ? 'Loading...' : `${items.length} investigation${items.length === 1 ? '' : 's'}`}
            </p>
          </div>
        </div>
      </section>

      {error && <ErrorState message={error} />}

      {loading && !data ? (
        <Loading label="Loading investigations..." />
      ) : items.length === 0 ? (
        <EmptyState
          icon={hasFilters ? Search : ShieldAlert}
          title={hasFilters ? 'No investigations match your filters' : 'No investigations yet'}
          description={
            hasFilters
              ? 'Try changing the search term, status or priority filter.'
              : 'When AI risk discovery processes a complaint group, it proposes an investigation here for authority review. You can also trigger discovery from the Risk Discoveries page.'
          }
        />
      ) : (
        <>
          <section
            className="hidden overflow-x-auto rounded-2xl border border-slate-200 bg-white md:block"
            aria-label="Investigations list"
          >
            <table className="min-w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                <tr>
                  <th className="px-4 py-3">Investigation &amp; priority</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Assigned officer</th>
                  <th className="px-4 py-3">Evidence</th>
                  <th className="px-4 py-3">AI discovery</th>
                  <th className="px-4 py-3">Updated</th>
                  <th className="px-4 py-3">Action</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => (
                  <tr key={item.id} className="border-b border-slate-100 align-top last:border-0">
                    <td className="max-w-sm px-4 py-3">
                      <button
                        type="button"
                        onClick={() => openInvestigation(item.id)}
                        className="min-h-0 text-left font-semibold text-slate-900 hover:text-blue-700"
                      >
                        {item.title}
                      </button>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <PriorityBadge priority={item.priority} />
                        {item.ai_suggested && (
                          <span className="inline-flex items-center gap-1 text-xs text-violet-700">
                            <Bot size={12} aria-hidden="true" /> AI-suggested
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <InvestigationStatusBadge status={item.investigation_status} />
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600">{authorityListLabel(item)}</td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      {item.evidence_request_count ?? 0} request{(item.evidence_request_count ?? 0) === 1 ? '' : 's'}
                      <br />
                      {item.submission_count ?? 0} submission{(item.submission_count ?? 0) === 1 ? '' : 's'}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      {item.risk_discovery ? (
                        <>
                          <p className="font-semibold text-slate-800">
                            Score {item.risk_discovery.risk_score ?? '—'}/100
                          </p>
                          <p className="text-slate-500">
                            Confidence {formatPercent(item.risk_discovery.confidence)}
                          </p>
                        </>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                      {formatDateTime(item.updated_at)}
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => openInvestigation(item.id)}
                        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 text-xs font-semibold text-blue-800 hover:bg-blue-100"
                      >
                        {item.investigation_status === 'pending_review' ? 'Review proposal' : 'Open workflow'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="space-y-3 md:hidden" aria-label="Investigations cards">
            {items.map((item) => (
              <article key={item.id} className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h2 className="min-w-0 font-bold text-slate-900">{item.title}</h2>
                  <InvestigationStatusBadge status={item.investigation_status} />
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <PriorityBadge priority={item.priority} />
                  {item.ai_suggested && (
                    <span className="inline-flex items-center gap-1 text-xs text-violet-700">
                      <Bot size={12} aria-hidden="true" /> AI-suggested
                    </span>
                  )}
                </div>
                <p className="mt-2 text-xs text-slate-500">
                  Assigned: {authorityListLabel(item)} · Updated {formatDateTime(item.updated_at)}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {item.evidence_request_count ?? 0} request
                  {(item.evidence_request_count ?? 0) === 1 ? '' : 's'} · {item.submission_count ?? 0}{' '}
                  submission{(item.submission_count ?? 0) === 1 ? '' : 's'}
                </p>
                {item.risk_discovery && (
                  <p className="mt-1 text-xs text-slate-500">
                    AI discovery score {item.risk_discovery.risk_score ?? '—'}/100 · confidence{' '}
                    {formatPercent(item.risk_discovery.confidence)}
                  </p>
                )}
                <button
                  type="button"
                  onClick={() => openInvestigation(item.id)}
                  className="mt-3 inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50 px-3 text-sm font-semibold text-blue-800 hover:bg-blue-100"
                >
                  {item.investigation_status === 'pending_review' ? 'Review proposal' : 'Open workflow'}
                </button>
              </article>
            ))}
          </section>
        </>
      )}

      {selectedId && token && (
        <InvestigationWorkbench
          investigationId={selectedId}
          token={token}
          onClose={closeInvestigation}
          onChanged={() => setRefreshKey((value) => value + 1)}
        />
      )}
    </div>
  )
}

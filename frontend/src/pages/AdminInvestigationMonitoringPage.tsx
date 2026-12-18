import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  Camera,
  ClipboardList,
  Eye,
  History,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import { getErrorMessage } from '../services/api'
import { getInvestigation, getInvestigationMonitoring, getInvestigations } from '../services/risks'
import type {
  EvidenceRequestStatus,
  Investigation,
  InvestigationDetailResponse,
  InvestigationListResponse,
  InvestigationMonitoringResponse,
  InvestigationStatus,
  RiskLevel,
  SubmissionStatus,
} from '../types/risks'
import { DEFAULT_RISK_LABELS } from '../types/risks'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { Loading } from '../components/Loading'
import {
  DISCOVERY_STATUS_LABELS,
  InvestigationStatusBadge,
  INVESTIGATION_STATUS_LABELS,
  PriorityBadge,
  RiskDiscoveryDisclaimer,
} from '../components/risks/RiskUi'
import {
  actionLabel,
  AuditTrail,
  EvidenceRequestsReviewList,
  InvestigationInsights,
} from '../components/risks/InvestigationContext'
import { formatDateTime, formatPercent } from '../utils/ai'

const INVESTIGATION_KEYS: InvestigationStatus[] = [
  'pending_review',
  'approved',
  'in_progress',
  'awaiting_evidence',
  'completed',
  'rejected',
]

const PRIORITY_KEYS: RiskLevel[] = ['critical', 'high', 'medium', 'low']

const REQUEST_STATUS_KEYS: EvidenceRequestStatus[] = ['open', 'fulfilled', 'expired', 'cancelled']

const SUBMISSION_KEYS: SubmissionStatus[] = ['submitted', 'under_review', 'accepted', 'rejected']

const STATUS_FILTERS: Array<{ value: string; label: string }> = [
  { value: '', label: 'All statuses' },
  { value: 'pending_review', label: 'Pending Review' },
  { value: 'approved', label: 'Approved' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'awaiting_evidence', label: 'Awaiting Evidence' },
  { value: 'completed', label: 'Completed' },
  { value: 'rejected', label: 'Rejected' },
]

function submissionLabel(value: SubmissionStatus): string {
  if (value === 'under_review') return 'Under review'
  return value.charAt(0).toUpperCase() + value.slice(1)
}

// ---------------------------------------------------------------------------
// Read-only investigation detail modal
// ---------------------------------------------------------------------------
function AdminInvestigationModal({
  investigationId,
  token,
  onClose,
}: {
  investigationId: string
  token: string
  onClose: () => void
}) {
  const [detail, setDetail] = useState<InvestigationDetailResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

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
        setError(getErrorMessage(requestError, 'Could not load investigation details.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, investigationId])

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  const investigation = detail?.investigation
  const labels = detail?.labels ?? DEFAULT_RISK_LABELS

  return (
    <div
      className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-slate-950/50 p-2 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="Read-only investigation monitoring details"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="my-2 w-full max-w-5xl rounded-2xl border border-slate-200 bg-slate-50 shadow-xl sm:my-4">
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 rounded-t-2xl border-b border-slate-200 bg-white px-4 py-4 sm:px-5">
          <div className="min-w-0">
            <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
              <Eye size={13} aria-hidden="true" /> Read-only monitoring
            </p>
            <h2 className="mt-0.5 break-words text-lg font-bold text-slate-950">
              {investigation?.title || 'Loading investigation...'}
            </h2>
            {investigation && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <InvestigationStatusBadge status={investigation.investigation_status} />
                <PriorityBadge priority={investigation.priority} />
                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                  No admin workflow controls
                </span>
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close monitoring details"
            className="flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50"
          >
            <X size={18} />
          </button>
        </div>

        <div className="space-y-4 p-3 sm:p-5">
          {loading && !detail && <Loading label="Loading read-only investigation details..." />}
          {error && <ErrorState message={error} />}
          {detail && investigation && (
            <>
              <div className="rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-600">
                <strong>Read-only:</strong> admin accounts can monitor investigations, discoveries, AI
                reasoning, missing information and citizen evidence. Only approved authority officers
                can approve, reject, assign, publish evidence requests, review submissions or record
                conclusions.
              </div>
              <RiskDiscoveryDisclaimer labels={labels} />

              <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
                <h3 className="text-sm font-bold text-slate-900">Investigation overview</h3>
                <dl className="mt-2 grid gap-2 text-xs text-slate-600 sm:grid-cols-2 lg:grid-cols-3">
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Status</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {investigation.investigation_status_label}
                    </dd>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Assigned authority officer</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {investigation.assigned_authority?.full_name || 'Unassigned'}
                    </dd>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Priority</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">{investigation.priority}</dd>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Created</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {formatDateTime(investigation.created_at)}
                    </dd>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Last action</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {formatDateTime(investigation.last_action_at || investigation.updated_at)}
                    </dd>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Completed</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {formatDateTime(investigation.completed_at)}
                    </dd>
                  </div>
                </dl>
                {investigation.approved_at && (
                  <p className="mt-2 text-xs text-slate-500">
                    Approved {formatDateTime(investigation.approved_at)}
                  </p>
                )}
                {investigation.rejection_reason && (
                  <p className="mt-2 rounded-lg border border-red-200 bg-red-50 p-2 text-xs text-red-700">
                    <strong>Rejection reason:</strong> {investigation.rejection_reason}
                  </p>
                )}
                {investigation.conclusion && (
                  <p className="mt-2 whitespace-pre-wrap rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-900">
                    <strong>Recorded conclusion:</strong> {investigation.conclusion}
                  </p>
                )}
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
                <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <Camera size={16} className="text-blue-600" aria-hidden="true" /> Evidence requests
                  &amp; citizen submissions (read-only)
                </h3>
                <p className="mt-1 text-xs text-slate-500">
                  Admin monitoring can inspect evidence request details and signed evidence links, but
                  cannot change request or submission records.
                </p>
                <div className="mt-3">
                  <EvidenceRequestsReviewList
                    requests={detail.evidence_requests}
                    canReview={false}
                  />
                </div>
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
// Page
// ---------------------------------------------------------------------------
export function AdminInvestigationMonitoringPage() {
  const { session } = useAuth()
  const token = session?.access_token
  const [searchParams, setSearchParams] = useSearchParams()
  const focusParam = searchParams.get('focus')
  const [monitoring, setMonitoring] = useState<InvestigationMonitoringResponse | null>(null)
  const [monitoringLoading, setMonitoringLoading] = useState(true)
  const [monitoringError, setMonitoringError] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const debouncedSearch = useDebouncedValue(searchInput, 350)
  const [statusFilter, setStatusFilter] = useState('')
  const [priorityFilter, setPriorityFilter] = useState('')
  const [list, setList] = useState<InvestigationListResponse | null>(null)
  const [listLoading, setListLoading] = useState(true)
  const [listError, setListError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [selectedId, setSelectedId] = useState<string | null>(focusParam)

  useEffect(() => {
    if (focusParam) setSelectedId(focusParam)
  }, [focusParam])

  const closeDetail = () => {
    setSelectedId(null)
    if (searchParams.has('focus')) {
      const next = new URLSearchParams(searchParams)
      next.delete('focus')
      setSearchParams(next, { replace: true })
    }
  }

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setMonitoringLoading(true)
    getInvestigationMonitoring(token)
      .then((result) => {
        if (cancelled) return
        setMonitoring(result)
        setMonitoringError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setMonitoringError(
          getErrorMessage(requestError, 'Could not load investigation monitoring summary.'),
        )
      })
      .finally(() => {
        if (!cancelled) setMonitoringLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, refreshKey])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setListLoading(true)
    getInvestigations(token, {
      limit: 100,
      search: debouncedSearch.trim() || undefined,
      status: statusFilter || undefined,
      priority: priorityFilter || undefined,
    })
      .then((result) => {
        if (cancelled) return
        setList(result)
        setListError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setListError(getErrorMessage(requestError, 'Could not load investigations for monitoring.'))
      })
      .finally(() => {
        if (!cancelled) setListLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, debouncedSearch, statusFilter, priorityFilter, refreshKey])

  const items: Investigation[] = list?.investigations ?? []
  const hasFilters = Boolean(searchInput.trim() || statusFilter || priorityFilter)
  const clearFilters = () => {
    setSearchInput('')
    setStatusFilter('')
    setPriorityFilter('')
  }
  const authorityActivity = (monitoring?.authority_activity ?? []).filter(
    (entry) => entry.actor_role === 'authority',
  )
  const loadingAny = monitoringLoading || listLoading
  const labels = monitoring?.labels ?? DEFAULT_RISK_LABELS

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">Admin</p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <Search size={24} className="text-violet-600" aria-hidden="true" /> Investigation
            monitoring
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">
            Read-only monitoring of risk discoveries, investigations, authority workflow activity,
            evidence requests, submissions and unresolved high-priority investigations.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            to="/admin/risk"
            className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-violet-200 bg-white px-3 text-sm font-semibold text-violet-800 hover:bg-violet-50"
          >
            <ShieldAlert size={15} aria-hidden="true" /> Risk discoveries
          </Link>
          <button
            type="button"
            onClick={() => setRefreshKey((value) => value + 1)}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw size={15} className={loadingAny ? 'animate-spin' : ''} aria-hidden="true" />{' '}
            Refresh
          </button>
        </div>
      </div>

      <p className="flex items-start gap-2 rounded-xl border border-slate-300 bg-slate-100 p-3 text-xs leading-5 text-slate-700">
        <ShieldCheck size={15} className="mt-0.5 shrink-0 text-slate-500" aria-hidden="true" />
        <span>
          <strong>Read-only admin monitoring.</strong> Admin accounts cannot approve, reject, assign,
          publish evidence requests, review citizen submissions, edit evidence or record conclusions.
          Those workflow actions are restricted to approved authority officers and recorded in the
          audit trail.
        </span>
      </p>

      {monitoringError && <ErrorState message={monitoringError} />}

      {monitoringLoading && !monitoring ? (
        <Loading label="Loading monitoring summary..." />
      ) : monitoring ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            <article className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-500">Risk discoveries</p>
                <ShieldAlert size={17} className="text-violet-600" aria-hidden="true" />
              </div>
              <p className="mt-2 text-3xl font-bold text-slate-950">
                {monitoring.discoveries.total}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {monitoring.discoveries.by_status.pending_review ?? 0} pending ·{' '}
                {monitoring.discoveries.by_status.under_investigation ?? 0} under investigation ·{' '}
                {monitoring.discoveries.by_status.authority_verified ?? 0} verified
              </p>
            </article>
            <article className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-500">Investigations</p>
                <ClipboardList size={17} className="text-blue-600" aria-hidden="true" />
              </div>
              <p className="mt-2 text-3xl font-bold text-slate-950">
                {monitoring.investigations.total}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {monitoring.investigations.by_status.pending_review} pending review ·{' '}
                {monitoring.investigations.by_status.in_progress} in progress ·{' '}
                {monitoring.investigations.by_status.completed} completed
              </p>
            </article>
            <article className="rounded-2xl border border-red-200 bg-red-50/40 p-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-600">Unresolved high priority</p>
                <AlertTriangle size={17} className="text-red-600" aria-hidden="true" />
              </div>
              <p className="mt-2 text-3xl font-bold text-red-800">
                {monitoring.investigations.unresolved_high_priority_count}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                High or critical priority and not completed or rejected
              </p>
            </article>
            <article className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-500">Evidence requests</p>
                <Camera size={17} className="text-blue-600" aria-hidden="true" />
              </div>
              <p className="mt-2 text-3xl font-bold text-slate-950">
                {monitoring.evidence_requests.total}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {monitoring.evidence_requests.by_status.open} open ·{' '}
                {monitoring.evidence_requests.by_status.fulfilled} fulfilled ·{' '}
                {monitoring.evidence_requests.by_status.expired} expired
              </p>
            </article>
            <article className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <p className="text-xs text-slate-500">Citizen submissions</p>
                <Activity size={17} className="text-emerald-600" aria-hidden="true" />
              </div>
              <p className="mt-2 text-3xl font-bold text-slate-950">
                {monitoring.evidence_submissions.total}
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {monitoring.evidence_submissions.by_status.submitted} submitted ·{' '}
                {monitoring.evidence_submissions.by_status.accepted} accepted ·{' '}
                {monitoring.evidence_submissions.by_status.rejected} rejected
              </p>
            </article>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="text-sm font-bold text-slate-900">Investigations by status &amp; priority</h2>
              <div className="mt-3 flex flex-wrap gap-2">
                {INVESTIGATION_KEYS.map((key) => (
                  <span
                    key={key}
                    className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700"
                  >
                    {INVESTIGATION_STATUS_LABELS[key]}
                    <strong className="text-slate-900">
                      {monitoring.investigations.by_status[key] ?? 0}
                    </strong>
                  </span>
                ))}
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {PRIORITY_KEYS.map((key) => (
                  <span
                    key={key}
                    className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700"
                  >
                    <span className="capitalize">{key}</span> priority
                    <strong className="text-slate-900">
                      {monitoring.investigations.by_priority[key] ?? 0}
                    </strong>
                  </span>
                ))}
              </div>
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="text-sm font-bold text-slate-900">Discoveries, requests &amp; submissions</h2>
              <div className="mt-3 flex flex-wrap gap-2">
                {(Object.keys(monitoring.discoveries.by_status) as Array<keyof typeof monitoring.discoveries.by_status>).map((key) => (
                  <span
                    key={key}
                    className="inline-flex items-center gap-2 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs text-violet-800"
                  >
                    {DISCOVERY_STATUS_LABELS[key] ?? key}
                    <strong>{monitoring.discoveries.by_status[key] ?? 0}</strong>
                  </span>
                ))}
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {REQUEST_STATUS_KEYS.map((key) => (
                  <span
                    key={key}
                    className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs capitalize text-slate-700"
                  >
                    {key} requests
                    <strong className="text-slate-900">
                      {monitoring.evidence_requests.by_status[key] ?? 0}
                    </strong>
                  </span>
                ))}
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {SUBMISSION_KEYS.map((key) => (
                  <span
                    key={key}
                    className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700"
                  >
                    {submissionLabel(key)} submissions
                    <strong className="text-slate-900">
                      {monitoring.evidence_submissions.by_status[key] ?? 0}
                    </strong>
                  </span>
                ))}
              </div>
              {Object.keys(monitoring.discoveries.by_category).length > 0 && (
                <div className="mt-3 border-t border-slate-100 pt-3">
                  <p className="text-xs font-semibold text-slate-600">Discoveries by category</p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    {Object.entries(monitoring.discoveries.by_category).map(([category, count]) => (
                      <span
                        key={category}
                        className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-600"
                      >
                        {category}: <strong className="text-slate-900">{count}</strong>
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </section>
          </div>

          <section
            className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5"
            aria-label="Unresolved high-priority investigations"
          >
            <h2 className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <AlertTriangle size={16} className="text-red-600" aria-hidden="true" /> Unresolved
              high-priority investigations
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              High or critical priority investigations that are not completed or rejected.
            </p>
            {monitoring.unresolved_high_priority.length === 0 ? (
              <div className="mt-3">
                <EmptyState
                  icon={ShieldCheck}
                  title="No unresolved high-priority investigations"
                  description="There are currently no high or critical priority investigations awaiting completion or rejection."
                />
              </div>
            ) : (
              <div className="mt-3 grid gap-3 lg:grid-cols-2">
                {monitoring.unresolved_high_priority.map((item) => (
                  <article
                    key={item.id}
                    className="rounded-xl border border-red-200 bg-red-50/40 p-3"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="font-semibold text-slate-900">{item.title}</p>
                        <div className="mt-1 flex flex-wrap items-center gap-2">
                          <PriorityBadge priority={item.priority} />
                          <InvestigationStatusBadge status={item.investigation_status} />
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => setSelectedId(item.id)}
                        className="inline-flex min-h-10 items-center gap-1.5 rounded-xl border border-red-200 bg-white px-3 text-xs font-semibold text-red-800 hover:bg-red-50"
                      >
                        <Eye size={13} aria-hidden="true" /> Inspect
                      </button>
                    </div>
                    <p className="mt-1.5 text-xs text-slate-600">
                      Assigned: {item.assigned_authority?.full_name || 'Unassigned'} · Updated{' '}
                      {formatDateTime(item.updated_at)}
                    </p>
                    {item.risk_discovery && (
                      <p className="mt-1 text-xs text-slate-500">
                        Discovery score {item.risk_discovery.risk_score ?? '—'}/100 · confidence{' '}
                        {formatPercent(item.risk_discovery.confidence)}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            )}
          </section>

          <div className="grid gap-4 xl:grid-cols-2">
            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Activity size={16} className="text-violet-600" aria-hidden="true" /> Authority activity
              </h2>
              {authorityActivity.length === 0 ? (
                <p className="mt-3 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 text-sm text-slate-500">
                  No authority workflow actions recorded yet.
                </p>
              ) : (
                <div className="mt-3 overflow-x-auto">
                  <table className="min-w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2 pr-3">Officer</th>
                        <th className="py-2 pr-3">Actions</th>
                        <th className="py-2 pr-3">Last action</th>
                        <th className="py-2">Breakdown</th>
                      </tr>
                    </thead>
                    <tbody>
                      {authorityActivity.map((entry) => (
                        <tr
                          key={entry.actor_id || 'unknown'}
                          className="border-b border-slate-100 align-top last:border-0"
                        >
                          <td className="py-2 pr-3 font-semibold text-slate-800">
                            {entry.actor_name || 'Authority officer'}
                          </td>
                          <td className="py-2 pr-3 text-slate-700">{entry.action_count}</td>
                          <td className="whitespace-nowrap py-2 pr-3 text-slate-500">
                            {formatDateTime(entry.last_action_at)}
                          </td>
                          <td className="py-2">
                            <div className="flex flex-wrap gap-1">
                              {Object.entries(entry.actions).map(([action, count]) => (
                                <span
                                  key={action}
                                  className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] text-slate-600"
                                >
                                  {actionLabel(action)}: {count}
                                </span>
                              ))}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <History size={16} className="text-slate-500" aria-hidden="true" /> Recent workflow actions
              </h2>
              {monitoring.recent_actions.length === 0 ? (
                <p className="mt-3 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 text-sm text-slate-500">
                  No workflow audit actions recorded yet.
                </p>
              ) : (
                <ol className="mt-3 max-h-96 space-y-2 overflow-y-auto pr-1">
                  {monitoring.recent_actions.slice(0, 30).map((action) => (
                    <li
                      key={action.id}
                      className="rounded-xl border border-slate-100 bg-slate-50 p-3"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <p className="text-xs font-semibold text-slate-800">
                          {actionLabel(action.action)}
                        </p>
                        <time className="text-[11px] text-slate-500">
                          {formatDateTime(action.created_at)}
                        </time>
                      </div>
                      <p className="mt-0.5 text-[11px] text-slate-500">
                        {action.actor
                          ? `${action.actor.full_name || 'User'}${action.actor.role ? ` · ${action.actor.role}` : ''}`
                          : 'System / AI'}
                      </p>
                      {action.reason && (
                        <p className="mt-1 text-xs text-slate-700">
                          <strong>Reason:</strong> {action.reason}
                        </p>
                      )}
                      <button
                        type="button"
                        onClick={() => setSelectedId(action.investigation_id)}
                        className="mt-1.5 inline-flex min-h-9 items-center gap-1 text-[11px] font-semibold text-blue-700 hover:underline"
                      >
                        <Eye size={12} aria-hidden="true" /> Inspect investigation
                      </button>
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </div>
        </>
      ) : null}

      <section className="space-y-3" aria-label="All investigations read-only monitoring">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
            <ClipboardList size={19} className="text-violet-600" aria-hidden="true" /> All
            investigations
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Latest investigations (up to 100 matching records). Select any row to inspect AI
            reasoning, evidence discipline, complaint group details, evidence requests, submissions
            and audit trail in read-only mode.
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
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
                aria-label="Filter investigations by status"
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
                aria-label="Filter investigations by priority"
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
                {listLoading ? 'Loading...' : `${items.length} shown`}
              </p>
            </div>
          </div>
        </div>

        {listError && <ErrorState message={listError} />}

        {listLoading && !list ? (
          <Loading label="Loading investigations..." />
        ) : items.length === 0 ? (
          <EmptyState
            icon={hasFilters ? Search : ClipboardList}
            title={hasFilters ? 'No investigations match your filters' : 'No investigations yet'}
            description={
              hasFilters
                ? 'Try changing the search term, status or priority filter.'
                : 'Investigations proposed from AI risk discoveries will appear here for read-only monitoring.'
            }
          />
        ) : (
          <>
            <section
              className="hidden overflow-x-auto rounded-2xl border border-slate-200 bg-white md:block"
              aria-label="Monitoring investigations table"
            >
              <table className="min-w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Investigation</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Assigned officer</th>
                    <th className="px-4 py-3">Evidence</th>
                    <th className="px-4 py-3">Discovery</th>
                    <th className="px-4 py-3">Updated</th>
                    <th className="px-4 py-3">Monitor</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => (
                    <tr key={item.id} className="border-b border-slate-100 align-top last:border-0">
                      <td className="max-w-sm px-4 py-3">
                        <p className="font-semibold text-slate-900">{item.title}</p>
                        <div className="mt-1">
                          <PriorityBadge priority={item.priority} />
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <InvestigationStatusBadge status={item.investigation_status} />
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {item.assigned_authority?.full_name || 'Unassigned'}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {item.evidence_request_count ?? 0} request
                        {(item.evidence_request_count ?? 0) === 1 ? '' : 's'}
                        <br />
                        {item.submission_count ?? 0} submission
                        {(item.submission_count ?? 0) === 1 ? '' : 's'}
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
                          onClick={() => setSelectedId(item.id)}
                          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-violet-200 bg-violet-50 px-3 text-xs font-semibold text-violet-800 hover:bg-violet-100"
                        >
                          <Eye size={13} aria-hidden="true" /> View read-only
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>

            <section className="space-y-3 md:hidden" aria-label="Monitoring investigations cards">
              {items.map((item) => (
                <article
                  key={item.id}
                  className="rounded-2xl border border-slate-200 bg-white p-4"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <h3 className="min-w-0 font-bold text-slate-900">{item.title}</h3>
                    <InvestigationStatusBadge status={item.investigation_status} />
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <PriorityBadge priority={item.priority} />
                    <span className="text-xs text-slate-500">
                      Updated {formatDateTime(item.updated_at)}
                    </span>
                  </div>
                  <p className="mt-2 text-xs text-slate-500">
                    Assigned: {item.assigned_authority?.full_name || 'Unassigned'}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    {item.evidence_request_count ?? 0} request
                    {(item.evidence_request_count ?? 0) === 1 ? '' : 's'} ·{' '}
                    {item.submission_count ?? 0} submission
                    {(item.submission_count ?? 0) === 1 ? '' : 's'}
                  </p>
                  <button
                    type="button"
                    onClick={() => setSelectedId(item.id)}
                    className="mt-3 inline-flex min-h-11 w-full items-center justify-center gap-1.5 rounded-xl border border-violet-200 bg-violet-50 px-3 text-sm font-semibold text-violet-800 hover:bg-violet-100"
                  >
                    <Eye size={14} aria-hidden="true" /> View read-only details
                  </button>
                </article>
              ))}
            </section>
          </>
        )}
      </section>

      <RiskDiscoveryDisclaimer labels={labels} />

      {selectedId && token && (
        <AdminInvestigationModal
          investigationId={selectedId}
          token={token}
          onClose={closeDetail}
        />
      )}
    </div>
  )
}

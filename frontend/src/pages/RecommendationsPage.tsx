import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowUpRight,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  RefreshCw,
  Sparkles,
  X,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import { getErrorMessage } from '../services/api'
import {
  editRecommendation,
  generateRecommendations,
  getRecommendation,
  getRecommendations,
  updateRecommendationStatus,
} from '../services/intelligence'
import { getRisks } from '../services/risks'
import type {
  Recommendation,
  RecommendationGenerateBatchResponse,
  RecommendationListResponse,
  RecommendationStatus,
} from '../types/intelligence'
import type { RiskDiscoverySummary, RiskLevel } from '../types/risks'
import { Loading } from '../components/Loading'
import { ErrorState } from '../components/ErrorState'
import { EmptyState } from '../components/EmptyState'
import { RiskLevelBadge } from '../components/ai/AiUi'
import {
  DiscoveryStatusBadge,
  InvestigationStatusBadge,
  PriorityBadge,
} from '../components/risks/RiskUi'
import {
  RECOMMENDATION_STATUS_LABELS,
  RECOMMENDATION_STATUS_OPTIONS,
  RISK_CATEGORIES,
  RecommendationDisclaimer,
  RecommendationStatusBadge,
  SEVERITY_OPTIONS,
} from '../components/intelligence/IntelligenceUi'
import { formatDateTime, formatPercent } from '../utils/ai'

const PAGE_LIMIT = 10

const NEXT_STATUS_ACTIONS: Record<
  RecommendationStatus,
  Array<{ status: RecommendationStatus; label: string; style: 'approve' | 'reject' | 'progress' | 'complete' }>
> = {
  pending_review: [
    { status: 'approved', label: 'Approve', style: 'approve' },
    { status: 'rejected', label: 'Reject', style: 'reject' },
  ],
  approved: [
    { status: 'in_progress', label: 'Mark in progress', style: 'progress' },
    { status: 'completed', label: 'Mark completed', style: 'complete' },
  ],
  in_progress: [{ status: 'completed', label: 'Mark completed', style: 'complete' }],
  rejected: [],
  completed: [],
}

const ACTION_STYLES: Record<string, string> = {
  approve: 'bg-emerald-600 text-white hover:bg-emerald-700',
  reject: 'bg-red-600 text-white hover:bg-red-700',
  progress: 'bg-blue-600 text-white hover:bg-blue-700',
  complete: 'bg-teal-600 text-white hover:bg-teal-700',
}

function RecommendationReviewPanel({
  recommendationId,
  token,
  role,
  onClose,
  onChanged,
}: {
  recommendationId: string
  token: string
  role: 'authority' | 'admin'
  onClose: () => void
  onChanged: () => void
}) {
  const isOfficer = role === 'authority'
  const [recommendation, setRecommendation] = useState<Recommendation | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [comments, setComments] = useState('')
  const [actionPending, setActionPending] = useState(false)
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')

  const [editMode, setEditMode] = useState(false)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [benefit, setBenefit] = useState('')
  const [priority, setPriority] = useState<RiskLevel>('medium')
  const [limitations, setLimitations] = useState('')
  const [editComments, setEditComments] = useState('')
  const [editError, setEditError] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    getRecommendation(token, recommendationId)
      .then((result) => {
        if (cancelled) return
        const item = result.recommendation
        setRecommendation(item)
        setComments(item.review_comments ?? '')
        setTitle(item.recommendation_title)
        setDescription(item.recommendation_description)
        setBenefit(item.expected_safety_benefit ?? '')
        setPriority(item.suggested_priority)
        setLimitations(item.limitations.join('\n'))
        setEditComments('')
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load the recommendation.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, recommendationId, refreshKey])

  const applyUpdated = (updated: Recommendation) => {
    setRecommendation(updated)
    setComments(updated.review_comments ?? '')
    onChanged()
  }

  const handleStatus = async (status: RecommendationStatus) => {
    if (!recommendation || !isOfficer) return
    const comment = comments.trim()
    if (status === 'rejected' && comment.length < 3) {
      setActionError('Please provide a review comment explaining why the recommendation is rejected.')
      return
    }
    setActionPending(true)
    setActionError('')
    setNotice('')
    try {
      const result = await updateRecommendationStatus(token, recommendation.id, {
        status,
        review_comments: comment || undefined,
      })
      applyUpdated(result.recommendation)
      setNotice(`Recommendation status updated to ${RECOMMENDATION_STATUS_LABELS[status]}.`)
    } catch (requestError: unknown) {
      setActionError(getErrorMessage(requestError, 'Could not update the recommendation status.'))
    } finally {
      setActionPending(false)
    }
  }

  const handleSaveEdit = async () => {
    if (!recommendation || !isOfficer) return
    const limitationItems = limitations
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
    const payload: Record<string, unknown> = {}
    if (title.trim() && title.trim() !== recommendation.recommendation_title) {
      payload.recommendation_title = title.trim()
    }
    if (description.trim() && description.trim() !== recommendation.recommendation_description) {
      payload.recommendation_description = description.trim()
    }
    if (benefit.trim() !== (recommendation.expected_safety_benefit ?? '')) {
      payload.expected_safety_benefit = benefit.trim()
    }
    if (priority !== recommendation.suggested_priority) {
      payload.suggested_priority = priority
    }
    if (limitationItems.join('\n') !== recommendation.limitations.join('\n')) {
      payload.limitations = limitationItems
    }
    if (editComments.trim()) payload.review_comments = editComments.trim()
    if (Object.keys(payload).length === 0) {
      setEditError('Make at least one change before saving.')
      return
    }
    setSavingEdit(true)
    setEditError('')
    setNotice('')
    try {
      const result = await editRecommendation(
        token,
        recommendation.id,
        payload as Parameters<typeof editRecommendation>[2],
      )
      applyUpdated(result.recommendation)
      setEditMode(false)
      setNotice('Recommendation changes saved.')
    } catch (requestError: unknown) {
      setEditError(getErrorMessage(requestError, 'Could not save recommendation changes.'))
    } finally {
      setSavingEdit(false)
    }
  }

  const riskPath = role === 'authority' ? '/authority/risks' : '/admin/risk'
  const investigationsPath =
    role === 'authority' ? '/authority/investigations' : '/admin/investigations'
  const current = recommendation
  const actions = current ? NEXT_STATUS_ACTIONS[current.recommendation_status] ?? [] : []
  const editable = current
    ? current.recommendation_status === 'pending_review' ||
      current.recommendation_status === 'approved' ||
      current.recommendation_status === 'in_progress'
    : false

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center overflow-y-auto bg-slate-950/40 p-3 sm:p-6">
      <div
        className="w-full max-w-4xl rounded-2xl border border-slate-200 bg-white shadow-xl"
        role="dialog"
        aria-modal="true"
        aria-label="Recommendation review"
      >
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 rounded-t-2xl border-b border-slate-200 bg-white p-4 sm:p-5">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-violet-700">
              AI road-safety recommendation
            </p>
            <h2 className="mt-1 text-lg font-bold text-slate-950">
              {current?.recommendation_title || 'Recommendation review'}
            </h2>
            {current && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <RecommendationStatusBadge status={current.recommendation_status} />
                <PriorityBadge priority={current.suggested_priority} />
                {current.risk_category && (
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                    {current.risk_category}
                  </span>
                )}
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50"
            aria-label="Close recommendation review"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="space-y-4 p-4 sm:p-5">
          {loading && !current ? (
            <Loading label="Loading recommendation..." />
          ) : error && !current ? (
            <div className="space-y-3">
              <ErrorState message={error} />
              <button
                type="button"
                onClick={() => setRefreshKey((value) => value + 1)}
                className="min-h-11 rounded-xl border border-slate-200 px-4 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                Retry
              </button>
            </div>
          ) : current ? (
            <>
              <RecommendationDisclaimer labels={current.labels} />
              {!isOfficer && (
                <p className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-xs leading-5 text-blue-900">
                  Admin accounts can review recommendation evidence and status history in read-only
                  mode. Only approved authority officers can approve, reject, edit or update
                  recommendations.
                </p>
              )}
              {notice && (
                <p className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
                  <CheckCircle2 size={16} aria-hidden="true" /> {notice}
                </p>
              )}
              {actionError && <ErrorState message={actionError} />}

              <section className="rounded-xl border border-slate-200 p-4">
                <h3 className="text-sm font-bold text-slate-900">Recommendation details</h3>
                <p className="mt-2 whitespace-pre-line text-sm leading-6 text-slate-700">
                  {current.recommendation_description}
                </p>
                <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
                  <div>
                    <dt className="text-xs text-slate-500">Expected safety benefit</dt>
                    <dd className="mt-0.5 text-slate-800">
                      {current.expected_safety_benefit || '-'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Suggested priority</dt>
                    <dd className="mt-0.5 text-slate-800 capitalize">
                      {current.suggested_priority}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">AI confidence</dt>
                    <dd className="mt-0.5 text-slate-800">{formatPercent(current.confidence)}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Model / analyzed at</dt>
                    <dd className="mt-0.5 text-slate-800">
                      {current.model || '-'} | {formatDateTime(current.analyzed_at)}
                    </dd>
                  </div>
                </dl>
                {current.limitations.length > 0 && (
                  <div className="mt-3">
                    <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Limitations
                    </p>
                    <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-slate-700">
                      {current.limitations.map((item, index) => (
                        <li key={`${index}-${item}`}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </section>

              <section className="rounded-xl border border-violet-200 bg-violet-50/40 p-4">
                <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <Bot size={16} className="text-violet-600" aria-hidden="true" /> Supporting evidence
                </h3>
                {current.supporting_evidence_items.length === 0 ? (
                  <p className="mt-2 text-sm text-slate-500">
                    No supporting evidence items were provided.
                  </p>
                ) : (
                  <ul className="mt-2 list-disc space-y-1.5 pl-5 text-sm leading-6 text-slate-700">
                    {current.supporting_evidence_items.map((item, index) => (
                      <li key={`${index}-${item}`}>{item}</li>
                    ))}
                  </ul>
                )}
              </section>

              <section className="grid gap-3 lg:grid-cols-2">
                <div className="rounded-xl border border-slate-200 p-4">
                  <h3 className="text-sm font-bold text-slate-900">Related risk discovery</h3>
                  {current.related_risk_discovery ? (
                    <div className="mt-2 space-y-2 text-sm">
                      <p className="font-semibold text-slate-900">
                        {current.related_risk_discovery.title || 'Risk discovery'}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <RiskLevelBadge
                          level={current.related_risk_discovery.risk_level}
                          showPreliminary={false}
                        />
                        {current.related_risk_discovery.discovery_status && (
                          <DiscoveryStatusBadge
                            status={current.related_risk_discovery.discovery_status}
                          />
                        )}
                      </div>
                      <p className="text-xs text-slate-600">
                        {current.related_risk_discovery.risk_category || 'Uncategorised'} | score{' '}
                        {current.related_risk_discovery.risk_score ?? '-'}/100 |{' '}
                        {current.related_risk_discovery.supporting_complaint_count} supporting
                        complaint
                        {current.related_risk_discovery.supporting_complaint_count === 1 ? '' : 's'}
                      </p>
                      <p className="text-xs text-slate-600">
                        Location: {current.related_risk_discovery.location_label || '-'}
                      </p>
                      {current.risk_discovery_id && (
                        <Link
                          to={`${riskPath}?focus=${current.risk_discovery_id}`}
                          className="inline-flex min-h-10 items-center gap-1.5 text-xs font-semibold text-blue-700 hover:underline"
                        >
                          Open risk discovery detail <ArrowUpRight size={14} aria-hidden="true" />
                        </Link>
                      )}
                    </div>
                  ) : (
                    <p className="mt-2 text-sm text-slate-500">No linked discovery available.</p>
                  )}
                </div>
                <div className="rounded-xl border border-slate-200 p-4">
                  <h3 className="text-sm font-bold text-slate-900">Related investigation</h3>
                  {current.related_investigation ? (
                    <div className="mt-2 space-y-2 text-sm">
                      <p className="font-semibold text-slate-900">
                        {current.related_investigation.title || 'Investigation'}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        {current.related_investigation.investigation_status && (
                          <InvestigationStatusBadge
                            status={current.related_investigation.investigation_status}
                          />
                        )}
                        {current.related_investigation.priority && (
                          <PriorityBadge priority={current.related_investigation.priority} />
                        )}
                      </div>
                      <p className="text-xs text-slate-600">
                        {current.related_investigation.conclusion
                          ? `Authority conclusion: ${current.related_investigation.conclusion}`
                          : 'No authority conclusion recorded yet.'}
                      </p>
                      {current.investigation_id && (
                        <Link
                          to={`${investigationsPath}?focus=${current.investigation_id}`}
                          className="inline-flex min-h-10 items-center gap-1.5 text-xs font-semibold text-blue-700 hover:underline"
                        >
                          Open investigation detail <ArrowUpRight size={14} aria-hidden="true" />
                        </Link>
                      )}
                    </div>
                  ) : (
                    <p className="mt-2 text-sm text-slate-500">No linked investigation available.</p>
                  )}
                </div>
              </section>

              <section className="rounded-xl border border-slate-200 p-4">
                <h3 className="text-sm font-bold text-slate-900">Review and audit trail</h3>
                <dl className="mt-2 grid gap-3 text-sm sm:grid-cols-2">
                  <div>
                    <dt className="text-xs text-slate-500">Reviewed by</dt>
                    <dd className="mt-0.5 text-slate-800">
                      {current.reviewed_by_name || (current.reviewed_by ? 'Unknown' : 'Not reviewed yet')}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Reviewed at</dt>
                    <dd className="mt-0.5 text-slate-800">{formatDateTime(current.reviewed_at)}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Modified by</dt>
                    <dd className="mt-0.5 text-slate-800">
                      {current.modified_by_name || (current.modified_by ? 'Unknown' : 'Not modified')}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Modified at</dt>
                    <dd className="mt-0.5 text-slate-800">{formatDateTime(current.modified_at)}</dd>
                  </div>
                </dl>
                <div className="mt-3">
                  <label className="block text-xs font-medium text-slate-600" htmlFor="review-comments">
                    Review comments
                  </label>
                  <textarea
                    id="review-comments"
                    rows={3}
                    value={comments}
                    onChange={(event) => setComments(event.target.value)}
                    disabled={!isOfficer || actionPending}
                    placeholder="Record review findings or reasons. Required when rejecting."
                    className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm text-slate-800 disabled:bg-slate-50"
                  />
                </div>
                {isOfficer && actions.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {actions.map((action) => (
                      <button
                        key={action.status}
                        type="button"
                        disabled={actionPending}
                        onClick={() => void handleStatus(action.status)}
                        className={`min-h-11 rounded-xl px-4 text-sm font-semibold disabled:opacity-60 ${ACTION_STYLES[action.style]}`}
                      >
                        {action.label}
                      </button>
                    ))}
                    {editable && !editMode && (
                      <button
                        type="button"
                        onClick={() => {
                          setEditMode(true)
                          setEditError('')
                          setTitle(current.recommendation_title)
                          setDescription(current.recommendation_description)
                          setBenefit(current.expected_safety_benefit ?? '')
                          setPriority(current.suggested_priority)
                          setLimitations(current.limitations.join('\n'))
                          setEditComments('')
                        }}
                        className="min-h-11 rounded-xl border border-slate-300 px-4 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        Edit recommendation
                      </button>
                    )}
                  </div>
                )}
                {isOfficer &&
                  actions.length === 0 &&
                  current.recommendation_status !== 'completed' &&
                  current.recommendation_status !== 'rejected' && (
                    <p className="mt-3 text-xs text-slate-500">
                      No further status transitions are available for this recommendation.
                    </p>
                  )}
                {(current.recommendation_status === 'rejected' ||
                  current.recommendation_status === 'completed') && (
                  <p className="mt-3 text-xs text-slate-500">
                    This recommendation is {current.recommendation_status} and can no longer be
                    edited or transitioned.
                  </p>
                )}
              </section>

              {isOfficer && editMode && (
                <section className="rounded-xl border border-blue-200 bg-blue-50/40 p-4">
                  <h3 className="text-sm font-bold text-slate-900">Edit recommendation</h3>
                  {editError && (
                    <div className="mt-2">
                      <ErrorState message={editError} />
                    </div>
                  )}
                  <div className="mt-3 grid gap-3">
                    <label className="block text-xs font-medium text-slate-600">
                      Title
                      <input
                        type="text"
                        value={title}
                        maxLength={200}
                        onChange={(event) => setTitle(event.target.value)}
                        className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
                      />
                    </label>
                    <label className="block text-xs font-medium text-slate-600">
                      Description
                      <textarea
                        rows={4}
                        value={description}
                        maxLength={2000}
                        onChange={(event) => setDescription(event.target.value)}
                        className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800"
                      />
                    </label>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className="block text-xs font-medium text-slate-600">
                        Expected safety benefit
                        <textarea
                          rows={3}
                          value={benefit}
                          maxLength={1000}
                          onChange={(event) => setBenefit(event.target.value)}
                          className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800"
                        />
                      </label>
                      <label className="block text-xs font-medium text-slate-600">
                        Suggested priority
                        <select
                          value={priority}
                          onChange={(event) => setPriority(event.target.value as RiskLevel)}
                          className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
                        >
                          {['low', 'medium', 'high', 'critical'].map((level) => (
                            <option key={level} value={level}>
                              {level}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>
                    <label className="block text-xs font-medium text-slate-600">
                      Limitations (one per line)
                      <textarea
                        rows={3}
                        value={limitations}
                        onChange={(event) => setLimitations(event.target.value)}
                        className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-800"
                      />
                    </label>
                    <label className="block text-xs font-medium text-slate-600">
                      Edit note / review comment (optional)
                      <input
                        type="text"
                        value={editComments}
                        maxLength={2000}
                        onChange={(event) => setEditComments(event.target.value)}
                        className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
                      />
                    </label>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={savingEdit}
                      onClick={() => void handleSaveEdit()}
                      className="min-h-11 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
                    >
                      {savingEdit ? 'Saving...' : 'Save changes'}
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditMode(false)}
                      className="min-h-11 rounded-xl border border-slate-300 px-4 text-sm font-semibold text-slate-700 hover:bg-white"
                    >
                      Cancel edit
                    </button>
                  </div>
                </section>
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  )
}

export function RecommendationsPage({ role = 'authority' }: { role?: 'authority' | 'admin' }) {
  const { session } = useAuth()
  const token = session?.access_token
  const isOfficer = role === 'authority'

  const [statusFilter, setStatusFilter] = useState('')
  const [priorityFilter, setPriorityFilter] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const debouncedSearch = useDebouncedValue(searchInput, 350)
  const [page, setPage] = useState(0)
  const [data, setData] = useState<RecommendationListResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [selectedId, setSelectedId] = useState<string | null>(null)

  const [generatingAll, setGeneratingAll] = useState(false)
  const [generateMessage, setGenerateMessage] = useState('')
  const [generateError, setGenerateError] = useState('')
  const [generateDetails, setGenerateDetails] = useState<string[]>([])
  const [showSingleForm, setShowSingleForm] = useState(false)
  const [discoveries, setDiscoveries] = useState<RiskDiscoverySummary[]>([])
  const [discoveriesLoading, setDiscoveriesLoading] = useState(false)
  const [discoveryError, setDiscoveryError] = useState('')
  const [discoveryId, setDiscoveryId] = useState('')
  const [generatingSingle, setGeneratingSingle] = useState(false)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    getRecommendations(token, {
      status: statusFilter || undefined,
      priority: priorityFilter || undefined,
      category: categoryFilter || undefined,
      search: debouncedSearch.trim() || undefined,
      limit: PAGE_LIMIT,
      offset: page * PAGE_LIMIT,
    })
      .then((result) => {
        if (cancelled) return
        setData(result)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load recommendations.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, statusFilter, priorityFilter, categoryFilter, debouncedSearch, page, refreshKey])

  const refresh = useCallback(() => setRefreshKey((value) => value + 1), [])

  const resetPage = () => setPage(0)

  const loadDiscoveries = async () => {
    if (!token) return
    setDiscoveriesLoading(true)
    setDiscoveryError('')
    try {
      const result = await getRisks(token, { limit: 100, sort: 'newest' })
      setDiscoveries(result.risks.filter((risk) => risk.discovery_status !== 'dismissed'))
    } catch (requestError: unknown) {
      setDiscoveryError(getErrorMessage(requestError, 'Could not load risk discoveries.'))
    } finally {
      setDiscoveriesLoading(false)
    }
  }

  const handleGenerateAll = async () => {
    if (!token || !isOfficer) return
    setGeneratingAll(true)
    setGenerateMessage('')
    setGenerateError('')
    setGenerateDetails([])
    try {
      const result = (await generateRecommendations(token, {
        generate_all: true,
      })) as RecommendationGenerateBatchResponse
      setGenerateMessage(
        `Checked ${result.checked_discoveries} discoveries: generated ${result.generated_count} recommendations, skipped ${result.skipped_count} existing ones, ${result.error_count} error${result.error_count === 1 ? '' : 's'}.`,
      )
      setGenerateDetails(
        result.errors.map(
          (item) =>
            `${item.title || item.risk_discovery_id || 'Discovery'}: ${item.error}`,
        ),
      )
      refresh()
    } catch (requestError: unknown) {
      setGenerateError(
        getErrorMessage(requestError, 'Could not generate recommendations for discoveries.'),
      )
    } finally {
      setGeneratingAll(false)
    }
  }

  const handleGenerateSingle = async () => {
    if (!token || !isOfficer) return
    if (!discoveryId) {
      setDiscoveryError('Select a risk discovery first.')
      return
    }
    setGeneratingSingle(true)
    setGenerateMessage('')
    setGenerateError('')
    setGenerateDetails([])
    try {
      const result = await generateRecommendations(token, { risk_discovery_id: discoveryId })
      const alreadyExists = 'already_exists' in result && Boolean(result.already_exists)
      setGenerateMessage(
        alreadyExists
          ? 'Recommendations already exist for this discovery (nothing was regenerated).'
          : `Generated ${result.generated_count} recommendation${result.generated_count === 1 ? '' : 's'} for review.`,
      )
      refresh()
    } catch (requestError: unknown) {
      setGenerateError(getErrorMessage(requestError, 'Could not generate recommendations.'))
    } finally {
      setGeneratingSingle(false)
    }
  }

  const items = useMemo(() => data?.recommendations ?? [], [data])
  const hasFilters = Boolean(
    statusFilter || priorityFilter || categoryFilter || searchInput.trim(),
  )

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">
            {role === 'admin' ? 'Admin - read only oversight' : 'Authority'}
          </p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <ClipboardCheck size={24} className="text-violet-600" aria-hidden="true" /> AI
            road-safety recommendations
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">
            Evidence-based AI recommendations for authority review. Recommendations start as pending
            review and are never auto-approved.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {isOfficer && (
            <button
              type="button"
              disabled={generatingAll}
              onClick={() => void handleGenerateAll()}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-60"
            >
              <Sparkles size={16} aria-hidden="true" />
              {generatingAll ? 'Generating...' : 'Generate for eligible discoveries'}
            </button>
          )}
          <button
            type="button"
            onClick={refresh}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>

      <RecommendationDisclaimer labels={data?.labels} />

      {isOfficer && (
        <section className="rounded-2xl border border-violet-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-slate-900">Generate recommendations</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Generation uses discovery evidence, complaint groups and image analysis findings. It
                never creates recommendations without supporting evidence and never auto-approves them.
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setShowSingleForm((value) => !value)
                if (!showSingleForm && discoveries.length === 0) void loadDiscoveries()
              }}
              className="min-h-11 rounded-xl border border-violet-200 bg-violet-50 px-3 text-sm font-semibold text-violet-800 hover:bg-violet-100"
            >
              {showSingleForm ? 'Hide single discovery form' : 'Generate for one discovery'}
            </button>
          </div>
          {showSingleForm && (
            <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
              <label className="block flex-1 text-xs font-medium text-slate-600">
                Risk discovery
                <select
                  value={discoveryId}
                  onChange={(event) => setDiscoveryId(event.target.value)}
                  disabled={discoveriesLoading}
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
                >
                  <option value="">
                    {discoveriesLoading ? 'Loading discoveries...' : 'Select a discovery'}
                  </option>
                  {discoveries.map((risk) => (
                    <option key={risk.id} value={risk.id}>
                      {risk.title} ({risk.risk_level || 'unrated'} | {risk.location_label || 'no location'})
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                disabled={generatingSingle || !discoveryId}
                onClick={() => void handleGenerateSingle()}
                className="min-h-11 rounded-xl bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-60"
              >
                {generatingSingle ? 'Generating...' : 'Generate recommendation'}
              </button>
            </div>
          )}
          {discoveryError && (
            <div className="mt-2">
              <ErrorState message={discoveryError} />
            </div>
          )}
          {generateError && (
            <div className="mt-3">
              <ErrorState message={generateError} />
            </div>
          )}
          {generateMessage && (
            <p className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
              {generateMessage}
            </p>
          )}
          {generateDetails.length > 0 && (
            <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-amber-800">
              {generateDetails.map((detail, index) => (
                <li key={`${index}-${detail}`}>{detail}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-4" aria-label="Recommendation filters">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block text-xs font-medium text-slate-600">
            Status
            <select
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value)
                resetPage()
              }}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
            >
              {RECOMMENDATION_STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-medium text-slate-600">
            Priority
            <select
              value={priorityFilter}
              onChange={(event) => {
                setPriorityFilter(event.target.value)
                resetPage()
              }}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
            >
              {SEVERITY_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.value ? `${option.label} priority` : 'All priorities'}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-medium text-slate-600">
            Risk category
            <select
              value={categoryFilter}
              onChange={(event) => {
                setCategoryFilter(event.target.value)
                resetPage()
              }}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
            >
              <option value="">All risk categories</option>
              {RISK_CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {category}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs font-medium text-slate-600">
            Search
            <input
              type="search"
              value={searchInput}
              onChange={(event) => {
                setSearchInput(event.target.value)
                resetPage()
              }}
              placeholder="Title or description"
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
            />
          </label>
        </div>
      </section>

      {error && <ErrorState message={error} />}

      {loading && !data ? (
        <Loading label="Loading recommendations..." />
      ) : items.length === 0 ? (
        <EmptyState
          icon={ClipboardCheck}
          title="No recommendations found"
          description={
            hasFilters
              ? 'No recommendations match the current filters.'
              : 'No AI recommendations have been generated yet. Authority officers can generate evidence-based recommendations for eligible risk discoveries.'
          }
        />
      ) : (
        <>
          <div className="grid gap-3">
            {items.map((item) => (
              <article key={item.id} className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <RecommendationStatusBadge status={item.recommendation_status} />
                      <PriorityBadge priority={item.suggested_priority} />
                      {item.risk_category && (
                        <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                          {item.risk_category}
                        </span>
                      )}
                    </div>
                    <h2 className="mt-2 text-base font-bold text-slate-950">
                      {item.recommendation_title}
                    </h2>
                    <p className="mt-1 line-clamp-2 text-sm leading-6 text-slate-600">
                      {item.recommendation_description}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedId(item.id)}
                    className="min-h-11 shrink-0 rounded-xl border border-blue-200 bg-blue-50 px-4 text-sm font-semibold text-blue-800 hover:bg-blue-100"
                  >
                    Review evidence &amp; status
                  </button>
                </div>
                <div className="mt-3 grid gap-2 text-xs text-slate-600 sm:grid-cols-2 lg:grid-cols-4">
                  <p>
                    <span className="text-slate-500">Related discovery: </span>
                    {item.related_risk_discovery ? (
                      <Link
                        to={`${role === 'authority' ? '/authority/risks' : '/admin/risk'}?focus=${item.risk_discovery_id}`}
                        className="font-semibold text-blue-700 hover:underline"
                      >
                        {item.related_risk_discovery.title || 'View discovery'}
                      </Link>
                    ) : (
                      '-'
                    )}
                  </p>
                  <p>
                    <span className="text-slate-500">Confidence: </span>
                    {formatPercent(item.confidence)}
                  </p>
                  <p>
                    <span className="text-slate-500">Evidence items: </span>
                    {item.supporting_evidence_items.length}
                  </p>
                  <p>
                    <span className="text-slate-500">Updated: </span>
                    {formatDateTime(item.updated_at)}
                  </p>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  {item.reviewed_by_name && <span>Reviewed by {item.reviewed_by_name}</span>}
                  {item.reviewed_at && <span>on {formatDateTime(item.reviewed_at)}</span>}
                  {item.modified_by_name && <span>| Edited by {item.modified_by_name}</span>}
                  {item.ai_generated && (
                    <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2 py-0.5 font-medium text-violet-800">
                      <Bot size={11} aria-hidden="true" /> AI-generated - preliminary
                    </span>
                  )}
                </div>
              </article>
            ))}
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-slate-200 bg-white p-3">
            <p className="text-xs text-slate-500">
              Page {page + 1} - showing {items.length} recommendation{items.length === 1 ? '' : 's'}
            </p>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={page === 0 || loading}
                onClick={() => setPage((value) => Math.max(0, value - 1))}
                className="min-h-11 rounded-xl border border-slate-200 px-4 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={!data?.has_more || loading}
                onClick={() => setPage((value) => value + 1)}
                className="min-h-11 rounded-xl border border-slate-200 px-4 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                Next
              </button>
            </div>
          </div>
        </>
      )}

      {selectedId && token && (
        <RecommendationReviewPanel
          recommendationId={selectedId}
          token={token}
          role={role}
          onClose={() => setSelectedId(null)}
          onChanged={refresh}
        />
      )}
    </div>
  )
}

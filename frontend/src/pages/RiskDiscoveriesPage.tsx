import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  ArrowUpRight,
  Bot,
  ClipboardList,
  Layers,
  MapPin,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  X,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import { getErrorMessage } from '../services/api'
import { getAiGroups } from '../services/ai'
import { discoverRisk, getRisk, getRisks } from '../services/risks'
import type { AiGroupsResponse } from '../types/ai'
import type {
  DiscoveryAiFinding,
  RiskDiscoveryDetail,
  RiskDiscoverySummary,
  RiskLabels,
  RiskListResponse,
  RoleName,
} from '../types/risks'
import { DEFAULT_RISK_LABELS } from '../types/risks'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { Loading } from '../components/Loading'
import { RiskLevelBadge } from '../components/ai/AiUi'
import {
  DiscoveryStatusBadge,
  EvidenceDisciplinePanel,
  InvestigationStatusBadge,
  RiskDiscoveryDisclaimer,
  RiskScoreMeter,
} from '../components/risks/RiskUi'
import { formatDateTime, formatPercent } from '../utils/ai'

const RISK_CATEGORIES = [
  'Pedestrian safety risk',
  'Road infrastructure risk',
  'Poor visibility risk',
  'Night-time safety risk',
  'Unsafe intersection risk',
  'School-zone safety risk',
  'Two-wheeler safety risk',
  'Drainage and waterlogging risk',
  'Road signage and marking risk',
  'Other emerging road risks',
]

const DISCOVERY_FILTER_OPTIONS: Array<{ value: string; label: string }> = [
  { value: '', label: 'All discovery statuses' },
  { value: 'pending_review', label: 'Pending Review' },
  { value: 'requires_information', label: 'Requires Information' },
  { value: 'investigation_proposed', label: 'Investigation Proposed' },
  { value: 'under_investigation', label: 'Under Investigation' },
  { value: 'authority_verified', label: 'Authority Verified' },
  { value: 'dismissed', label: 'Dismissed' },
]

const SORT_OPTIONS = [
  { value: 'newest', label: 'Newest first' },
  { value: 'oldest', label: 'Oldest first' },
  { value: 'score_desc', label: 'Risk score: high to low' },
  { value: 'score_asc', label: 'Risk score: low to high' },
  { value: 'confidence_desc', label: 'Confidence: high to low' },
  { value: 'confidence_asc', label: 'Confidence: low to high' },
]

function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleDateString()
}

function RiskDetailModal({
  riskId,
  token,
  role,
  onClose,
}: {
  riskId: string
  token: string
  role: RoleName
  onClose: () => void
}) {
  const [detail, setDetail] = useState<RiskDiscoveryDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    getRisk(token, riskId)
      .then((result) => {
        if (cancelled) return
        setDetail(result.risk)
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load risk discovery details.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
    // Detail is keyed by riskId/token; onClose is intentionally omitted.
  }, [riskId, token])

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [onClose])

  const labels: RiskLabels = detail?.labels ?? DEFAULT_RISK_LABELS
  const isCitizen = role === 'citizen'
  const isAuthority = role === 'authority'
  const investigationsPath =
    role === 'authority'
      ? '/authority/investigations'
      : role === 'admin'
        ? '/admin/investigations'
        : '/citizen/investigations'

  return (
    <div
      className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-slate-950/50 p-3 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label="Risk discovery details"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="my-4 w-full max-w-3xl rounded-2xl border border-slate-200 bg-white shadow-xl">
        <div className="sticky top-0 z-10 flex items-start justify-between gap-3 rounded-t-2xl border-b border-slate-200 bg-white px-5 py-4">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Risk discovery detail
            </p>
            <h2 className="mt-0.5 break-words text-lg font-bold text-slate-950">
              {detail?.title || 'Loading discovery...'}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close risk discovery details"
            className="flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-xl border border-slate-200 text-slate-600 hover:bg-slate-50"
          >
            <X size={18} />
          </button>
        </div>

        <div className="space-y-4 p-5">
          {loading && <Loading label="Loading discovery details..." />}
          {error && <ErrorState message={error} />}
          {detail && !loading && (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <RiskLevelBadge level={detail.risk_level} />
                <DiscoveryStatusBadge status={detail.discovery_status} />
                {detail.risk_category && (
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600">
                    {detail.risk_category}
                  </span>
                )}
                <span className="rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs font-medium text-violet-800">
                  Preliminary AI discovery
                </span>
              </div>

              {isCitizen && (
                <p className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-xs text-blue-800">
                  Only details related to your own reports are shown. Other citizens&apos; report details
                  remain private.
                </p>
              )}

              {detail.description && (
                <p className="text-sm leading-6 text-slate-700">{detail.description}</p>
              )}

              <section className="rounded-2xl border border-slate-200 bg-white p-4">
                <RiskScoreMeter score={detail.risk_score} confidence={detail.confidence} />
                <dl className="mt-3 grid gap-2 text-xs text-slate-600 sm:grid-cols-2">
                  <div className="flex items-start gap-2 rounded-lg bg-slate-50 p-2">
                    <MapPin size={14} className="mt-0.5 shrink-0 text-slate-400" aria-hidden="true" />
                    <div>
                      <dt className="text-slate-500">Location</dt>
                      <dd className="font-medium text-slate-800">
                        {detail.location_label || 'Location not provided'}
                      </dd>
                      {detail.latitude != null && detail.longitude != null && (
                        <dd className="text-slate-500">
                          {isCitizen ? 'Approximate coordinates: ' : 'Coordinates: '}
                          {detail.latitude.toFixed(isCitizen ? 3 : 4)}, {detail.longitude.toFixed(isCitizen ? 3 : 4)}
                        </dd>
                      )}
                    </div>
                  </div>
                  <div className="rounded-lg bg-slate-50 p-2">
                    <dt className="text-slate-500">Supporting reports &amp; provenance</dt>
                    <dd className="mt-0.5 font-medium text-slate-800">
                      {detail.supporting_complaint_count} supporting complaint
                      {detail.supporting_complaint_count === 1 ? '' : 's'}
                    </dd>
                    <dd className="text-slate-500">
                      {detail.model ? `Model: ${detail.model} · ` : ''}
                      Analyzed {formatDateTime(detail.analyzed_at)}
                    </dd>
                    <dd className="text-slate-500">Created {formatDateTime(detail.created_at)}</dd>
                  </div>
                </dl>
              </section>

              {detail.investigation && (
                <section className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <p className="text-xs font-semibold text-slate-600">Linked investigation</p>
                      <p className="mt-0.5 text-sm font-semibold text-slate-900">
                        {detail.investigation.title}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-2">
                        <InvestigationStatusBadge status={detail.investigation.investigation_status} />
                        <span className="text-xs text-slate-500">
                          Updated {formatDateTime(detail.investigation.updated_at)}
                        </span>
                      </div>
                    </div>
                    <Link
                      to={`${investigationsPath}?focus=${detail.investigation.id}`}
                      onClick={onClose}
                      className="inline-flex min-h-10 items-center gap-1.5 rounded-xl bg-blue-600 px-3 text-sm font-semibold text-white hover:bg-blue-700"
                    >
                      {isAuthority ? 'Open investigation workflow' : isCitizen ? 'Open investigation' : 'Open monitoring detail'}
                      <ArrowUpRight size={15} aria-hidden="true" />
                    </Link>
                  </div>
                  {!isCitizen && detail.investigation.conclusion && (
                    <p className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-800">
                      <strong>Recorded conclusion:</strong> {detail.investigation.conclusion}
                    </p>
                  )}
                  {!isCitizen && detail.investigation.rejection_reason && (
                    <p className="mt-2 rounded-lg border border-red-200 bg-red-50 p-2 text-xs text-red-700">
                      <strong>Rejection reason:</strong> {detail.investigation.rejection_reason}
                    </p>
                  )}
                </section>
              )}

              {detail.relationship_explanation && (
                <section className="rounded-2xl border border-violet-200 bg-violet-50/50 p-4">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-violet-900">
                    <Bot size={16} aria-hidden="true" /> Specific connection between reports
                  </h3>
                  <p className="mt-2 text-sm leading-6 text-slate-700">{detail.relationship_explanation}</p>
                </section>
              )}
              {detail.discovery_explanation && (
                <section className="rounded-2xl border border-slate-200 bg-white p-4">
                  <h3 className="text-sm font-bold text-slate-900">
                    AI-inferred potential risk (hypothesis, not a fact)
                  </h3>
                  <p className="mt-2 text-sm leading-6 text-slate-700">{detail.discovery_explanation}</p>
                </section>
              )}

              <section className="rounded-2xl border border-slate-200 bg-white p-4">
                <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <Layers size={16} className="text-violet-600" aria-hidden="true" /> Related complaint group
                </h3>
                <div className="mt-2 rounded-xl border border-slate-100 bg-slate-50 p-3 text-sm">
                  <p className="font-semibold text-slate-800">
                    {detail.related_group.group_title || 'Related complaint group'}
                  </p>
                  {!isCitizen && detail.related_group.group_description && (
                    <p className="mt-1 text-slate-600">{detail.related_group.group_description}</p>
                  )}
                  <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-600">
                    {detail.related_group.road_segment && (
                      <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                        {detail.related_group.road_segment}
                      </span>
                    )}
                    {detail.related_group.shared_risk_theme && (
                      <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                        Theme: {detail.related_group.shared_risk_theme}
                      </span>
                    )}
                    <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                      {detail.related_group.member_count} grouped report
                      {detail.related_group.member_count === 1 ? '' : 's'}
                    </span>
                    {!isCitizen && detail.related_group.grouping_confidence != null && (
                      <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                        Grouping confidence {formatPercent(detail.related_group.grouping_confidence)}
                      </span>
                    )}
                    <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                      Preliminary group
                    </span>
                  </div>
                  {!isCitizen && detail.related_group.grouping_explanation && (
                    <p className="mt-2 text-xs text-slate-500">{detail.related_group.grouping_explanation}</p>
                  )}
                  {!isCitizen && (detail.related_group.members?.length ?? 0) > 0 && (
                    <ul className="mt-2 space-y-1 text-xs text-slate-600">
                      {detail.related_group.members?.map((member) => (
                        <li key={member.complaint_id} className="rounded-lg border border-slate-200 bg-white p-2">
                          <span className="font-mono text-[10px] text-slate-500">{member.complaint_id}</span>
                          {' · '}
                          {member.relationship_type || 'grouped'}
                          {member.confidence_score != null
                            ? ` · ${formatPercent(member.confidence_score)} confidence`
                            : ''}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-4">
                <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                  <ClipboardList size={16} className="text-blue-600" aria-hidden="true" /> Supporting
                  complaints
                </h3>
                {detail.supporting_complaints.length === 0 ? (
                  <p className="mt-2 text-sm text-slate-500">No supporting complaints are visible.</p>
                ) : (
                  <ul className="mt-2 space-y-2">
                    {detail.supporting_complaints.map((complaint) => (
                      <li
                        key={complaint.complaint_id}
                        className="rounded-xl border border-slate-100 bg-slate-50 p-3 text-sm"
                      >
                        <p className="font-semibold text-slate-800">
                          {complaint.title || 'Complaint'}
                          {complaint.is_own && (
                            <span className="ml-2 rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">
                              Your report
                            </span>
                          )}
                        </p>
                        <p className="mt-0.5 text-xs text-slate-500">
                          {[complaint.category, complaint.severity ? `${complaint.severity} severity` : null]
                            .filter(Boolean)
                            .join(' · ')}
                          {!isCitizen && complaint.complaint_id ? ` · ${complaint.complaint_id}` : ''}
                        </p>
                        {!isCitizen && complaint.description && (
                          <p className="mt-1 text-slate-700">{complaint.description}</p>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
                {isCitizen && (
                  <p className="mt-2 text-xs text-slate-500">
                    Only your own reports are listed. Other citizens&apos; descriptions and evidence stay
                    private.
                  </p>
                )}
              </section>

              {!isCitizen && (
                <section className="rounded-2xl border border-slate-200 bg-white p-4">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <Sparkles size={16} className="text-violet-600" aria-hidden="true" /> Supporting AI
                    findings
                  </h3>
                  {detail.supporting_ai_findings.length === 0 && detail.text_findings.length === 0 ? (
                    <p className="mt-2 text-sm text-slate-500">
                      No supporting AI image or text findings are attached.
                    </p>
                  ) : (
                    <div className="mt-2 space-y-3">
                      {detail.supporting_ai_findings.length > 0 && (
                        <div className="space-y-2">
                          <p className="text-xs font-semibold text-slate-600">AI image findings</p>
                          {detail.supporting_ai_findings.map((finding: DiscoveryAiFinding, index) => (
                            <article
                              key={`${finding.evidence_id ?? 'finding'}-${index}`}
                              className="rounded-xl border border-violet-100 bg-violet-50/40 p-3"
                            >
                              <p className="text-xs font-semibold text-slate-800">
                                {finding.detected_issue || 'AI image finding'}
                                <span className="ml-2 font-normal text-slate-500">
                                  confidence {formatPercent(finding.confidence)}
                                  {finding.estimated_severity ? ` · ${finding.estimated_severity} severity` : ''}
                                </span>
                              </p>
                              {finding.description && (
                                <p className="mt-1 text-sm text-slate-700">{finding.description}</p>
                              )}
                              {finding.visual_evidence && (
                                <p className="mt-1 text-xs text-slate-500">
                                  Visual evidence: {finding.visual_evidence}
                                </p>
                              )}
                              {finding.additional_evidence_required && (
                                <p className="mt-1 text-xs text-amber-800">
                                  Additional evidence required for this image finding.
                                </p>
                              )}
                              <p className="mt-1 text-[11px] text-slate-400">
                                {[finding.model ? `Model: ${finding.model}` : null, finding.complaint_id ? `Report: ${finding.complaint_id}` : null]
                                  .filter(Boolean)
                                  .join(' · ')}
                              </p>
                            </article>
                          ))}
                        </div>
                      )}
                      {detail.text_findings.length > 0 && (
                        <div className="space-y-2">
                          <p className="text-xs font-semibold text-slate-600">AI text findings</p>
                          {detail.text_findings.map((finding, index) => (
                            <article
                              key={`${finding.complaint_id ?? 'text'}-${index}`}
                              className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm"
                            >
                              <p className="text-xs font-semibold text-slate-800">
                                {finding.main_issue || finding.issue_category || 'AI text finding'}
                                {finding.complaint_id && (
                                  <span className="ml-2 font-mono text-[10px] font-normal text-slate-500">
                                    {finding.complaint_id}
                                  </span>
                                )}
                              </p>
                              {finding.summary && <p className="mt-1 text-slate-700">{finding.summary}</p>}
                              {(finding.risk_indicators?.length ?? 0) > 0 && (
                                <p className="mt-1 text-xs text-slate-500">
                                  Risk indicators: {finding.risk_indicators?.join(', ')}
                                </p>
                              )}
                            </article>
                          ))}
                        </div>
                      )}
                    </div>
                  )}
                </section>
              )}

              <section className="rounded-2xl border border-slate-200 bg-white p-4">
                <h3 className="text-sm font-bold text-slate-900">Evidence discipline</h3>
                <p className="mt-1 text-xs text-slate-500">
                  Reported observations, AI-detected findings, AI-inferred hypotheses and authority-verified
                  findings are kept separate.
                </p>
                <div className="mt-3">
                  <EvidenceDisciplinePanel summary={detail.evidence_summary} labels={labels} />
                </div>
              </section>

              {(detail.missing_information.length > 0 || (detail.evidence_gaps?.length ?? 0) > 0) && (
                <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-amber-900">
                    <ShieldAlert size={16} aria-hidden="true" /> Missing information &amp; evidence gaps
                  </h3>
                  {detail.missing_information.length > 0 && (
                    <div className="mt-2">
                      <p className="text-xs font-semibold text-amber-900">Missing information</p>
                      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-amber-900">
                        {detail.missing_information.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {(detail.evidence_gaps?.length ?? 0) > 0 && (
                    <div className="mt-2">
                      <p className="text-xs font-semibold text-amber-900">Evidence gaps</p>
                      <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-amber-900">
                        {detail.evidence_gaps?.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </section>
              )}

              <RiskDiscoveryDisclaimer labels={labels} />
              <p className="text-xs text-slate-500">
                Discovery status: <strong>{detail.discovery_status.replaceAll('_', ' ')}</strong> ·
                Investigation status:{' '}
                <strong>{detail.investigation_status_label || 'Not proposed'}</strong>
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

export function RiskDiscoveriesPage({ role }: { role: RoleName }) {
  const { session } = useAuth()
  const token = session?.access_token
  const [searchParams, setSearchParams] = useSearchParams()
  const focusParam = searchParams.get('focus')
  const [searchInput, setSearchInput] = useState('')
  const debouncedSearch = useDebouncedValue(searchInput, 350)
  const [category, setCategory] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [riskLevel, setRiskLevel] = useState('')
  const [sort, setSort] = useState('newest')
  const [data, setData] = useState<RiskListResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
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

  // Authority-only discovery trigger
  const isAuthority = role === 'authority'
  const [groupsData, setGroupsData] = useState<AiGroupsResponse | null>(null)
  const [groupsError, setGroupsError] = useState('')
  const [groupsLoading, setGroupsLoading] = useState(false)
  const [groupId, setGroupId] = useState('')
  const [discovering, setDiscovering] = useState(false)
  const [discoverError, setDiscoverError] = useState('')
  const [discoverNotice, setDiscoverNotice] = useState('')
  const [groupsRefreshKey, setGroupsRefreshKey] = useState(0)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    getRisks(token, {
      limit: 100,
      search: debouncedSearch.trim() || undefined,
      category: category || undefined,
      status: statusFilter || undefined,
      risk_level: riskLevel || undefined,
      sort,
    })
      .then((result) => {
        if (cancelled) return
        setData(result)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load risk discoveries.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, debouncedSearch, category, statusFilter, riskLevel, sort, refreshKey])

  useEffect(() => {
    if (!token || !isAuthority) return
    let cancelled = false
    setGroupsLoading(true)
    getAiGroups(token, { limit: 100 })
      .then((result) => {
        if (cancelled) return
        setGroupsData(result)
        setGroupsError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setGroupsError(getErrorMessage(requestError, 'Could not load complaint groups for discovery.'))
      })
      .finally(() => {
        if (!cancelled) setGroupsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, isAuthority, groupsRefreshKey])

  const eligibleGroups = (groupsData?.groups ?? []).filter((group) => group.member_count >= 2)
  const hasFilters = Boolean(searchInput.trim() || category || statusFilter || riskLevel || sort !== 'newest')

  const clearFilters = () => {
    setSearchInput('')
    setCategory('')
    setStatusFilter('')
    setRiskLevel('')
    setSort('newest')
  }

  const runDiscovery = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!token || !groupId || discovering) return
    setDiscovering(true)
    setDiscoverError('')
    setDiscoverNotice('')
    try {
      const result = await discoverRisk(token, { group_id: groupId })
      if (result.created) {
        setDiscoverNotice(
          `Created a preliminary risk discovery "${result.risk.title}" and proposed an investigation for authority review.`,
        )
      } else {
        setDiscoverNotice(
          'A risk discovery and investigation already exist for this complaint group. Duplicate records were prevented.',
        )
      }
      setSelectedId(result.risk.id)
      setRefreshKey((key) => key + 1)
    } catch (requestError: unknown) {
      setDiscoverError(
        getErrorMessage(
          requestError,
          'AI risk discovery failed; no discovery was saved. Please retry.',
        ),
      )
    } finally {
      setDiscovering(false)
    }
  }

  const risks = data?.risks ?? []
  const labels = data?.labels ?? DEFAULT_RISK_LABELS
  const roleDescription =
    role === 'authority'
      ? 'Preliminary AI-discovered hidden road risks from related complaint groups. Review the evidence discipline, approve or reject investigation proposals, and record authority-verified outcomes.'
      : role === 'admin'
        ? 'Read-only view of preliminary AI-discovered risk discoveries. Admin accounts can monitor discoveries but cannot make workflow decisions.'
        : 'Preliminary AI-discovered risks linked to groups that include your reports. These are hypotheses requiring authority review, not confirmed or official safety findings.'

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">
            {role === 'authority' ? 'Authority' : role === 'admin' ? 'Admin' : 'Citizen'}
          </p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <ShieldAlert size={24} className="text-violet-600" aria-hidden="true" /> Risk discoveries
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">{roleDescription}</p>
        </div>
        <button
          type="button"
          onClick={() => setRefreshKey((key) => key + 1)}
          className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh
        </button>
      </div>

      <RiskDiscoveryDisclaimer labels={labels} />

      {isAuthority && (
        <section className="rounded-2xl border border-violet-200 bg-white p-5" aria-label="Run AI risk discovery">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Sparkles size={18} className="text-violet-600" aria-hidden="true" /> Discover hidden risk
                from a complaint group
              </h2>
              <p className="mt-1 text-xs text-slate-500">
                Uses the same AI service as automatic discovery. Only groups with at least 2 related
                complaints are eligible. AI only suggests an investigation proposal — nothing becomes
                active until an authorised authority officer approves it.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setGroupsRefreshKey((key) => key + 1)}
              className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 px-3 text-xs font-medium text-slate-600 hover:bg-slate-50"
            >
              <RefreshCw size={14} className={groupsLoading ? 'animate-spin' : ''} aria-hidden="true" /> Reload groups
            </button>
          </div>
          {groupsError && <div className="mt-3"><ErrorState message={groupsError} /></div>}
          {discoverError && <div className="mt-3"><ErrorState message={discoverError} /></div>}
          {discoverNotice && (
            <p className="mt-3 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800" role="status">
              {discoverNotice}
            </p>
          )}
          <form onSubmit={runDiscovery} className="mt-3 grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end">
            <label className="text-sm font-semibold text-slate-700">
              Complaint group
              <select
                className="mt-1.5 min-h-12 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm font-normal"
                value={groupId}
                onChange={(event) => setGroupId(event.target.value)}
                disabled={groupsLoading || eligibleGroups.length === 0}
              >
                <option value="">
                  {groupsLoading
                    ? 'Loading complaint groups...'
                    : eligibleGroups.length === 0
                      ? 'No eligible complaint groups (need 2+ related reports)'
                      : 'Select an eligible complaint group'}
                </option>
                {eligibleGroups.map((group) => (
                  <option key={group.id} value={group.id}>
                    {group.group_title} · {group.member_count} reports
                    {group.road_segment ? ` · ${group.road_segment}` : ''}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="submit"
              disabled={!groupId || discovering}
              className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-violet-600 px-4 text-sm font-semibold text-white hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <Sparkles size={16} aria-hidden="true" />
              {discovering ? 'Analyzing group...' : 'Run risk discovery'}
            </button>
          </form>
          <p className="mt-2 text-xs text-slate-500">
            Existing discoveries are reused; duplicate discoveries and investigation proposals are
            prevented.
          </p>
        </section>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white p-4" aria-label="Search and filter risk discoveries">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="relative text-xs font-semibold text-slate-600 lg:col-span-2">
            Search
            <Search size={16} className="pointer-events-none absolute left-3 top-[34px] text-slate-400" aria-hidden="true" />
            <input
              type="search"
              aria-label="Search risk discoveries"
              placeholder="Search title, description or location"
              className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 pl-9 pr-3 text-sm font-normal"
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
            />
          </label>
          <label className="text-xs font-semibold text-slate-600">
            Category
            <select
              aria-label="Filter by risk category"
              className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal"
              value={category}
              onChange={(event) => setCategory(event.target.value)}
            >
              <option value="">All categories</option>
              {RISK_CATEGORIES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-600">
            Discovery status
            <select
              aria-label="Filter by discovery status"
              className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
            >
              {DISCOVERY_FILTER_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-xs font-semibold text-slate-600">
            Risk level
            <select
              aria-label="Filter by risk level"
              className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal"
              value={riskLevel}
              onChange={(event) => setRiskLevel(event.target.value)}
            >
              <option value="">All risk levels</option>
              <option value="low">Low</option>
              <option value="medium">Medium</option>
              <option value="high">High</option>
              <option value="critical">Critical</option>
            </select>
          </label>
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <label className="text-xs font-semibold text-slate-600">
            Sort by
            <select
              aria-label="Sort risk discoveries"
              className="mt-1.5 min-h-11 w-full min-w-52 rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal"
              value={sort}
              onChange={(event) => setSort(event.target.value)}
            >
              {SORT_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          {hasFilters && (
            <button
              type="button"
              onClick={clearFilters}
              className="min-h-11 rounded-xl border border-slate-300 px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
            >
              Clear filters
            </button>
          )}
          <p className="ml-auto text-xs text-slate-500" role="status">
            {loading ? 'Loading...' : `${risks.length} discover${risks.length === 1 ? 'y' : 'ies'}`}
          </p>
        </div>
      </section>

      {error && <ErrorState message={error} />}

      {loading && !data ? (
        <Loading label="Loading risk discoveries..." />
      ) : risks.length === 0 ? (
        <EmptyState
          icon={hasFilters ? Search : ShieldAlert}
          title={hasFilters ? 'No risk discoveries match your filters' : 'No risk discoveries yet'}
          description={
            hasFilters
              ? 'Try changing your search terms, category, status or risk level filters.'
              : role === 'citizen'
                ? 'When related reports are grouped and analysed by AI, preliminary risk discoveries linked to your reports will appear here. They require authority review.'
                : role === 'authority'
                  ? 'Risk discoveries are created automatically after AI grouping finds 2+ related complaints, or you can run discovery on an eligible complaint group above.'
                  : 'No risk discoveries have been generated yet. Discoveries appear after AI grouping finds related complaints.'
          }
        />
      ) : (
        <>
          {/* Desktop table */}
          <section className="hidden overflow-x-auto rounded-2xl border border-slate-200 bg-white md:block" aria-label="Risk discoveries list">
            <table className="min-w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                <tr>
                  <th className="px-4 py-3">Title &amp; category</th>
                  <th className="px-4 py-3">Location</th>
                  <th className="px-4 py-3">Preliminary score</th>
                  <th className="px-4 py-3">Confidence</th>
                  <th className="px-4 py-3">Supporting</th>
                  <th className="px-4 py-3">Investigation</th>
                  <th className="px-4 py-3">Date</th>
                  <th className="px-4 py-3">Action</th>
                </tr>
              </thead>
              <tbody>
                {risks.map((risk: RiskDiscoverySummary) => (
                  <tr key={risk.id} className="border-b border-slate-100 align-top last:border-0">
                    <td className="max-w-sm px-4 py-3">
                      <p className="font-semibold text-slate-900">{risk.title}</p>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <DiscoveryStatusBadge status={risk.discovery_status} />
                        {risk.risk_category && (
                          <span className="text-xs text-slate-500">{risk.risk_category}</span>
                        )}
                      </div>
                    </td>
                    <td className="max-w-44 px-4 py-3 text-xs text-slate-600">
                      {risk.location_label || '—'}
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-slate-900">{risk.risk_score ?? '—'}/100</p>
                      <RiskLevelBadge level={risk.risk_level} showPreliminary={false} />
                    </td>
                    <td className="px-4 py-3 text-slate-700">{formatPercent(risk.confidence)}</td>
                    <td className="px-4 py-3 text-slate-700">{risk.supporting_complaint_count}</td>
                    <td className="px-4 py-3">
                      {risk.investigation_status ? (
                        <InvestigationStatusBadge status={risk.investigation_status} />
                      ) : (
                        <span className="text-xs text-slate-400">Not proposed</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                      {formatDate(risk.created_at)}
                    </td>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => setSelectedId(risk.id)}
                        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-violet-200 bg-violet-50 px-3 text-xs font-semibold text-violet-800 hover:bg-violet-100"
                      >
                        View details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          {/* Mobile cards */}
          <section className="space-y-3 md:hidden" aria-label="Risk discoveries cards">
            {risks.map((risk) => (
              <article key={risk.id} className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h2 className="min-w-0 font-bold text-slate-900">{risk.title}</h2>
                  <DiscoveryStatusBadge status={risk.discovery_status} />
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  {[risk.risk_category, risk.location_label].filter(Boolean).join(' · ') || 'No category or location'}
                </p>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <RiskLevelBadge level={risk.risk_level} showPreliminary={false} />
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                    Score {risk.risk_score ?? '—'}/100
                  </span>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                    Confidence {formatPercent(risk.confidence)}
                  </span>
                  <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                    {risk.supporting_complaint_count} supporting
                  </span>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <span>Investigation:</span>
                  {risk.investigation_status ? (
                    <InvestigationStatusBadge status={risk.investigation_status} />
                  ) : (
                    <span>Not proposed</span>
                  )}
                  <span>· {formatDate(risk.created_at)}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedId(risk.id)}
                  className="mt-3 inline-flex min-h-10 w-full items-center justify-center gap-1.5 rounded-xl border border-violet-200 bg-violet-50 px-3 text-sm font-semibold text-violet-800 hover:bg-violet-100"
                >
                  View details &amp; evidence
                </button>
              </article>
            ))}
          </section>
        </>
      )}

      {selectedId && token && (
        <RiskDetailModal
          riskId={selectedId}
          token={token}
          role={role}
          onClose={closeDetail}
        />
      )}
    </div>
  )
}

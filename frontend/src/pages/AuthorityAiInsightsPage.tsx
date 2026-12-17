import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Bot,
  Image as ImageIcon,
  Layers,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  X,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../services/api'
import { getAiAnalyses, getAiGroup, getAiGroups } from '../services/ai'
import type {
  AiAnalysesResponse,
  AiGroupDetailResponse,
  AiGroupRiskSummary,
  AiGroupsResponse,
  AiStatus,
} from '../types/ai'
import { ErrorState } from '../components/ErrorState'
import {
  AiBadge,
  AiDisclaimer,
  AiSourceLegend,
  AiStatusBadge,
  ChipList,
  ConfidenceBar,
  PreliminaryTag,
  RiskLevelBadge,
  SeverityBadge,
} from '../components/ai/AiUi'
import { DEFAULT_AI_LABELS, formatDateTime, formatPercent } from '../utils/ai'

type TabKey = 'analyses' | 'groups'
type StatusFilter = 'all' | AiStatus

const STATUS_FILTERS: Array<{ key: StatusFilter; label: string }> = [
  { key: 'all', label: 'All' },
  { key: 'completed', label: 'Completed' },
  { key: 'processing', label: 'Processing' },
  { key: 'pending', label: 'Queued' },
  { key: 'failed', label: 'Failed' },
]

function factorValue(value: unknown): string {
  if (value == null) return '—'
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(2)
  if (Array.isArray(value)) return value.join(', ') || '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function RiskSummaryChips({ summary }: { summary: AiGroupRiskSummary | undefined }) {
  if (!summary) return null
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
      <RiskLevelBadge level={summary.highest_level} />
      <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
        Max score {summary.max_score ?? '—'} · avg {summary.average_score ?? '—'}
      </span>
      <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
        {summary.assessments_count} risk assessment{summary.assessments_count === 1 ? '' : 's'}
      </span>
    </div>
  )
}

export function AuthorityAiInsightsPage() {
  const { session } = useAuth()
  const token = session?.access_token
  const [analyses, setAnalyses] = useState<AiAnalysesResponse | null>(null)
  const [groups, setGroups] = useState<AiGroupsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [tab, setTab] = useState<TabKey>('analyses')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [selectedGroupId, setSelectedGroupId] = useState<string | null>(null)
  const [groupDetail, setGroupDetail] = useState<AiGroupDetailResponse | null>(null)
  const [groupDetailLoading, setGroupDetailLoading] = useState(false)
  const [groupDetailError, setGroupDetailError] = useState('')

  useEffect(() => {
    if (!token) return
    let cancelled = false
    Promise.all([getAiAnalyses(token, { limit: 100 }), getAiGroups(token, { limit: 100 })])
      .then(([analysesResult, groupsResult]) => {
        if (cancelled) return
        setAnalyses(analysesResult)
        setGroups(groupsResult)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load AI insights.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, refreshKey])

  const openGroup = async (groupId: string) => {
    if (!token) return
    setTab('groups')
    setSelectedGroupId(groupId)
    setGroupDetail(null)
    setGroupDetailError('')
    setGroupDetailLoading(true)
    try {
      const detail = await getAiGroup(token, groupId)
      setGroupDetail(detail)
    } catch (requestError: unknown) {
      setGroupDetailError(getErrorMessage(requestError, 'Could not load group details.'))
    } finally {
      setGroupDetailLoading(false)
    }
  }

  const closeGroup = () => {
    setSelectedGroupId(null)
    setGroupDetail(null)
    setGroupDetailError('')
  }

  const labels = analyses?.labels ?? groups?.labels ?? DEFAULT_AI_LABELS
  const analysisItems = analyses?.analyses ?? []
  const groupItems = groups?.groups ?? []
  const filteredAnalyses = analysisItems.filter((item) =>
    statusFilter === 'all' ? true : item.status === statusFilter,
  )
  const inProgress = analysisItems.filter(
    (item) => item.status === 'pending' || item.status === 'processing',
  ).length
  const failed = analysisItems.filter((item) => item.status === 'failed').length
  const needsReview = analysisItems.filter(
    (item) => item.analysis?.human_review_required || item.risk_assessment?.human_review_required,
  ).length

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">Authority</p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <Bot size={24} className="text-violet-600" aria-hidden="true" /> AI insights
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Preliminary AI complaint analyses, visual findings, intelligent groupings and risk
            estimates for human review.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setLoading(true)
            setRefreshKey((key) => key + 1)
          }}
          className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh
        </button>
      </div>

      <AiSourceLegend labels={labels} />
      <AiDisclaimer text={labels.risk_disclaimer} />

      {error && <ErrorState message={error} />}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        {[
          ['AI analyses', analysisItems.length],
          ['In progress', inProgress],
          ['Failed', failed],
          ['Needs human review', needsReview],
          ['Complaint groups', groupItems.length],
        ].map(([label, value]) => (
          <div key={label} className="rounded-2xl border border-slate-200 bg-white p-4">
            <p className="text-xs text-slate-500">{label}</p>
            <p className="mt-1 text-2xl font-bold text-slate-950">{value}</p>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="AI insights sections">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'analyses'}
          onClick={() => setTab('analyses')}
          className={`inline-flex min-h-10 items-center gap-2 rounded-xl border px-4 text-sm font-semibold ${
            tab === 'analyses'
              ? 'border-violet-300 bg-violet-50 text-violet-800'
              : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
          }`}
        >
          <Sparkles size={15} aria-hidden="true" /> AI analyses ({analysisItems.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'groups'}
          onClick={() => setTab('groups')}
          className={`inline-flex min-h-10 items-center gap-2 rounded-xl border px-4 text-sm font-semibold ${
            tab === 'groups'
              ? 'border-violet-300 bg-violet-50 text-violet-800'
              : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
          }`}
        >
          <Layers size={15} aria-hidden="true" /> Complaint groups ({groupItems.length})
        </button>
      </div>

      {loading && !analyses && !groups && (
        <p className="text-sm text-slate-500" role="status">Loading AI insights...</p>
      )}

      {tab === 'analyses' && (
        <section className="space-y-3" aria-label="AI analyses">
          <div className="flex flex-wrap gap-2">
            {STATUS_FILTERS.map((filter) => (
              <button
                key={filter.key}
                type="button"
                onClick={() => setStatusFilter(filter.key)}
                aria-pressed={statusFilter === filter.key}
                className={`min-h-9 rounded-full border px-3 text-xs font-medium ${
                  statusFilter === filter.key
                    ? 'border-violet-300 bg-violet-50 text-violet-800'
                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                }`}
              >
                {filter.label}
              </button>
            ))}
          </div>
          {filteredAnalyses.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-5 py-8 text-center text-sm text-slate-500">
              No AI analyses match this filter yet.
            </div>
          ) : (
            <div className="space-y-4">
              {filteredAnalyses.map((item) => {
                const analysis = item.analysis
                const text = analysis?.text ?? {}
                const risk = item.risk_assessment
                const group = item.related_group
                const findings = analysis?.image_findings ?? []
                return (
                  <article key={item.complaint_id} className="rounded-2xl border border-slate-200 bg-white p-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <Link
                          to={`/authority/reports/${item.complaint_id}`}
                          className="text-base font-bold text-slate-950 hover:text-blue-700"
                        >
                          {item.complaint?.title || `Complaint ${item.complaint_id.slice(0, 8)}…`}
                        </Link>
                        <p className="mt-1 text-xs text-slate-500">
                          {item.complaint?.category || 'Uncategorised'} ·{' '}
                          {item.complaint?.severity || 'unknown'} severity ·{' '}
                          {item.complaint?.road_name || 'road not provided'} · complaint status:{' '}
                          {item.complaint?.status?.replaceAll('_', ' ') || 'unknown'}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <AiStatusBadge status={item.status} />
                        {risk && <RiskLevelBadge level={risk.risk_level} />}
                      </div>
                    </div>

                    {item.status === 'completed' && analysis ? (
                      <div className="mt-4 space-y-4">
                        <div className="flex flex-wrap items-center gap-2">
                          <AiBadge>{labels.ai_findings}</AiBadge>
                          {analysis.human_review_required && <PreliminaryTag />}
                          {analysis.analyzed_at && (
                            <span className="text-xs text-slate-400">
                              Analyzed {formatDateTime(analysis.analyzed_at)}
                            </span>
                          )}
                        </div>

                        <div className="grid gap-4 lg:grid-cols-2">
                          <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                              <Sparkles size={14} className="text-violet-600" aria-hidden="true" /> AI text &
                              visual summary
                            </h3>
                            {text.summary && (
                              <p className="mt-2 text-sm leading-6 text-slate-700">{text.summary}</p>
                            )}
                            <dl className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
                              <div>
                                <dt className="text-xs text-slate-500">Main issue (AI)</dt>
                                <dd className="font-medium text-slate-900">{text.main_issue || '—'}</dd>
                              </div>
                              <div>
                                <dt className="text-xs text-slate-500">Shared risk theme (AI)</dt>
                                <dd className="font-medium text-slate-900">{text.shared_risk_theme || '—'}</dd>
                              </div>
                            </dl>
                            <div className="mt-2">
                              <ConfidenceBar value={text.confidence} label="AI text-understanding confidence" />
                            </div>
                            <div className="mt-2 grid gap-2 text-sm">
                              {(text.keywords ?? []).length > 0 && (
                                <div>
                                  <p className="mb-1 text-xs text-slate-500">AI keywords</p>
                                  <ChipList items={text.keywords} tone="violet" />
                                </div>
                              )}
                              {(text.risk_indicators ?? []).length > 0 && (
                                <div>
                                  <p className="mb-1 text-xs text-slate-500">AI risk indicators</p>
                                  <ChipList items={text.risk_indicators} tone="amber" />
                                </div>
                              )}
                              {(text.road_users ?? []).length > 0 && (
                                <div>
                                  <p className="mb-1 text-xs text-slate-500">Road users</p>
                                  <ChipList items={text.road_users} />
                                </div>
                              )}
                            </div>
                            <div className="mt-3">
                              <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-600">
                                <ImageIcon size={13} aria-hidden="true" /> Visual findings ({findings.length})
                              </p>
                              {findings.length === 0 ? (
                                <p className="mt-1 text-xs text-slate-500">
                                  No photographs were analyzed for this complaint.
                                </p>
                              ) : (
                                <ul className="mt-1 space-y-1.5">
                                  {findings.map((finding, index) => (
                                    <li
                                      key={`${finding.evidence_id ?? 'f'}-${index}`}
                                      className="rounded-lg border border-slate-200 bg-white p-2 text-xs text-slate-600"
                                    >
                                      <div className="flex flex-wrap items-center justify-between gap-2">
                                        <span className="font-semibold text-slate-800">
                                          {finding.detected_issue || 'Visual finding'}
                                        </span>
                                        <span className="flex flex-wrap items-center gap-1.5">
                                          <SeverityBadge severity={finding.estimated_severity} />
                                          <span className="rounded-full bg-slate-100 px-2 py-0.5">
                                            confidence {formatPercent(finding.confidence)}
                                          </span>
                                        </span>
                                      </div>
                                      {finding.description && <p className="mt-1">{finding.description}</p>}
                                      {finding.visual_evidence && (
                                        <p className="mt-1 text-slate-500">
                                          <span className="font-medium text-slate-600">Visible evidence: </span>
                                          {finding.visual_evidence}
                                        </p>
                                      )}
                                      {(finding.limitations ?? []).length > 0 && (
                                        <p className="mt-1 text-slate-500">
                                          <span className="font-medium text-slate-600">Limitations: </span>
                                          {finding.limitations.join('; ')}
                                        </p>
                                      )}
                                      {finding.additional_evidence_required && (
                                        <span className="mt-1 inline-flex rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                                          Additional evidence required
                                        </span>
                                      )}
                                    </li>
                                  ))}
                                </ul>
                              )}
                            </div>
                          </div>

                          <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
                            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                              <ShieldAlert size={14} className="text-violet-600" aria-hidden="true" /> AI
                              preliminary risk assessment
                            </h3>
                            {risk ? (
                              <div className="mt-2 space-y-2">
                                <div className="flex flex-wrap items-center gap-3">
                                  <span className="text-2xl font-bold text-slate-950">
                                    {risk.risk_score ?? '—'}
                                    <span className="text-sm font-normal text-slate-500"> / 100</span>
                                  </span>
                                  <RiskLevelBadge level={risk.risk_level} />
                                  <span className="text-xs text-slate-500">
                                    AI confidence {formatPercent(risk.confidence)}
                                  </span>
                                </div>
                                {risk.explanation && (
                                  <p className="text-sm leading-6 text-slate-700">{risk.explanation}</p>
                                )}
                                {(risk.missing_information ?? []).length > 0 && (
                                  <div>
                                    <p className="text-xs font-semibold text-slate-600">Missing information</p>
                                    <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-slate-600">
                                      {risk.missing_information.map((info, index) => (
                                        <li key={index}>{info}</li>
                                      ))}
                                    </ul>
                                  </div>
                                )}
                                <p className="text-xs text-slate-500">
                                  Supporting observations: {risk.supporting_complaint_count || 1}
                                  {risk.human_review_required ? ' · human review required' : ''}
                                </p>
                                <details className="rounded-lg border border-slate-200 bg-white p-2">
                                  <summary className="cursor-pointer text-xs font-medium text-slate-700">
                                    Evidence, supporting complaints & scoring factors
                                  </summary>
                                  <div className="mt-2 space-y-2 text-xs text-slate-600">
                                    {(risk.supporting_complaints ?? []).length > 0 && (
                                      <div>
                                        <p className="font-semibold text-slate-700">Supporting complaints</p>
                                        <div className="mt-1 flex flex-wrap gap-1.5">
                                          {(risk.supporting_complaints ?? []).map((id) => (
                                            <Link
                                              key={id}
                                              to={`/authority/reports/${id}`}
                                              className="rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 font-mono text-[11px] text-blue-700 hover:bg-blue-100"
                                            >
                                              {id.slice(0, 8)}…
                                            </Link>
                                          ))}
                                        </div>
                                      </div>
                                    )}
                                    {(risk.supporting_image_findings ?? []).length > 0 && (
                                      <div>
                                        <p className="font-semibold text-slate-700">Supporting image findings</p>
                                        <ul className="mt-1 space-y-1">
                                          {(risk.supporting_image_findings ?? []).map((finding, index) => (
                                            <li key={index}>
                                              {finding.detected_issue || 'Visual finding'} ·{' '}
                                              {finding.estimated_severity || 'unknown'} severity · confidence{' '}
                                              {formatPercent(finding.confidence)}
                                              {finding.visual_evidence ? ` — ${finding.visual_evidence}` : ''}
                                            </li>
                                          ))}
                                        </ul>
                                      </div>
                                    )}
                                    {risk.factors && (
                                      <div>
                                        <p className="font-semibold text-slate-700">Scoring factors</p>
                                        <dl className="mt-1 grid gap-x-4 sm:grid-cols-2">
                                          {Object.entries(risk.factors).map(([key, value]) => (
                                            <div
                                              key={key}
                                              className="flex justify-between gap-2 border-b border-slate-100 py-0.5"
                                            >
                                              <dt className="text-slate-500">{key.replaceAll('_', ' ')}</dt>
                                              <dd className="text-right font-medium text-slate-700">
                                                {factorValue(value)}
                                              </dd>
                                            </div>
                                          ))}
                                        </dl>
                                      </div>
                                    )}
                                  </div>
                                </details>
                              </div>
                            ) : (
                              <p className="mt-2 text-sm text-slate-500">
                                No preliminary risk assessment stored.
                              </p>
                            )}
                            {group && (
                              <div className="mt-3 rounded-lg border border-violet-200 bg-violet-50 p-3 text-xs text-violet-900">
                                <p className="flex items-center gap-1.5 font-semibold">
                                  <Layers size={13} aria-hidden="true" /> Related group: {group.group_title}
                                </p>
                                <p className="mt-1">
                                  {group.member_count} report{group.member_count === 1 ? '' : 's'} · grouping
                                  confidence {formatPercent(group.grouping_confidence)} · membership
                                  confidence {formatPercent(group.membership_confidence)}
                                </p>
                                {group.grouping_explanation && (
                                  <p className="mt-1 text-violet-800">{group.grouping_explanation}</p>
                                )}
                                <button
                                  type="button"
                                  onClick={() => void openGroup(group.id)}
                                  className="mt-2 inline-flex min-h-9 items-center rounded-lg bg-violet-600 px-3 text-xs font-semibold text-white hover:bg-violet-700"
                                >
                                  View group details
                                </button>
                              </div>
                            )}
                          </div>
                        </div>
                      </div>
                    ) : item.status === 'failed' ? (
                      <div className="mt-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">
                        AI analysis failed
                        {analysis?.error_code ? ` (${analysis.error_code})` : ''}:{' '}
                        {analysis?.error_message || 'Unknown error. Open the complaint to retry.'}
                      </div>
                    ) : (
                      <p className="mt-3 text-sm text-blue-700">
                        AI analysis is {item.status === 'pending' ? 'queued' : 'in progress'} in the
                        background. Refresh to see results.
                      </p>
                    )}
                  </article>
                )
              })}
            </div>
          )}
        </section>
      )}

      {tab === 'groups' && (
        <section className="space-y-4" aria-label="Complaint groups">
          {selectedGroupId && (
            <div className="rounded-2xl border border-violet-200 bg-white p-5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                  <Layers size={18} className="text-violet-600" aria-hidden="true" /> Group details
                </h2>
                <button
                  type="button"
                  onClick={closeGroup}
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-xl border border-slate-200 px-3 text-xs font-medium text-slate-600 hover:bg-slate-50"
                >
                  <X size={14} aria-hidden="true" /> Close
                </button>
              </div>
              {groupDetailLoading && (
                <p className="mt-3 text-sm text-slate-500" role="status">Loading group details...</p>
              )}
              {groupDetailError && <div className="mt-3"><ErrorState message={groupDetailError} /></div>}
              {groupDetail && (
                <div className="mt-4 space-y-4">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-lg font-bold text-slate-950">{groupDetail.group.group_title}</h3>
                      <AiBadge>{labels.ai_findings}</AiBadge>
                      <PreliminaryTag />
                    </div>
                    {groupDetail.group.group_description && (
                      <p className="mt-1 text-sm leading-6 text-slate-600">
                        {groupDetail.group.group_description}
                      </p>
                    )}
                    <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-600">
                      <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                        {groupDetail.group.member_count} report
                        {groupDetail.group.member_count === 1 ? '' : 's'}
                      </span>
                      {groupDetail.group.road_segment && (
                        <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                          Road segment: {groupDetail.group.road_segment}
                        </span>
                      )}
                      {groupDetail.group.shared_risk_theme && (
                        <span className="rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-violet-800">
                          Shared theme: {groupDetail.group.shared_risk_theme}
                        </span>
                      )}
                      <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                        AI grouping confidence {formatPercent(groupDetail.group.grouping_confidence)}
                      </span>
                    </div>
                    <div className="mt-2">
                      <RiskSummaryChips summary={groupDetail.group.risk_summary} />
                    </div>
                    {groupDetail.grouping_explanation && (
                      <p className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm leading-6 text-slate-700">
                        <span className="font-semibold">AI grouping explanation: </span>
                        {groupDetail.grouping_explanation}
                      </p>
                    )}
                  </div>

                  <div>
                    <h4 className="text-sm font-bold text-slate-900">
                      Members ({groupDetail.members.length})
                    </h4>
                    <div className="mt-2 space-y-3">
                      {groupDetail.members.map((member) => {
                        const memberRisk = member.risk_assessment
                        const memberText = member.ai_analysis?.text ?? {}
                        const evidence = member.grouping_evidence ?? {}
                        const evidenceReason =
                          typeof evidence.explanation === 'string'
                            ? evidence.explanation
                            : typeof evidence.reason === 'string'
                              ? evidence.reason
                              : null
                        return (
                          <article
                            key={member.complaint_id}
                            className="rounded-xl border border-slate-200 bg-slate-50/50 p-4"
                          >
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <div className="min-w-0">
                                <Link
                                  to={`/authority/reports/${member.complaint_id}`}
                                  className="font-semibold text-blue-700 hover:underline"
                                >
                                  {member.complaint?.title ||
                                    `Complaint ${member.complaint_id.slice(0, 8)}…`}
                                </Link>
                                <p className="mt-1 text-xs text-slate-500">
                                  {member.complaint?.category || 'Uncategorised'} ·{' '}
                                  {member.complaint?.severity || 'unknown'} severity ·{' '}
                                  {member.complaint?.road_name || 'road not provided'} · status:{' '}
                                  {member.complaint?.status?.replaceAll('_', ' ') || 'unknown'}
                                </p>
                              </div>
                              <div className="flex flex-wrap items-center gap-2 text-xs">
                                {memberRisk && <RiskLevelBadge level={memberRisk.risk_level} />}
                                <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-slate-600">
                                  Membership confidence {formatPercent(member.confidence_score)}
                                </span>
                              </div>
                            </div>
                            {member.complaint?.description && (
                              <p className="mt-2 text-sm leading-6 text-slate-600">
                                {member.complaint.description}
                              </p>
                            )}
                            {memberText.summary && (
                              <p className="mt-2 rounded-lg border border-violet-100 bg-violet-50/60 p-2 text-xs leading-5 text-slate-700">
                                <span className="font-semibold text-violet-800">AI summary: </span>
                                {memberText.summary}
                              </p>
                            )}
                            <div className="mt-2 grid gap-2 text-xs text-slate-600 sm:grid-cols-2">
                              {memberRisk && (
                                <div className="rounded-lg border border-slate-200 bg-white p-2">
                                  <p className="font-semibold text-slate-700">
                                    AI preliminary risk: {memberRisk.risk_score ?? '—'}/100 · confidence{' '}
                                    {formatPercent(memberRisk.confidence)}
                                  </p>
                                  {memberRisk.explanation && (
                                    <p className="mt-1 leading-5">{memberRisk.explanation}</p>
                                  )}
                                  {(memberRisk.missing_information ?? []).length > 0 && (
                                    <p className="mt-1 leading-5 text-slate-500">
                                      Missing: {memberRisk.missing_information.join(' ')}
                                    </p>
                                  )}
                                </div>
                              )}
                              <div className="rounded-lg border border-slate-200 bg-white p-2">
                                <p className="font-semibold text-slate-700">AI grouping evidence</p>
                                {evidenceReason && <p className="mt-1 leading-5">{evidenceReason}</p>}
                                <p className="mt-1 text-slate-500">
                                  Relationship: {member.relationship_type || 'corroborating'}
                                  {typeof evidence.similarity === 'number' &&
                                    ` · similarity ${formatPercent(evidence.similarity)}`}
                                  {typeof evidence.distance_meters === 'number' &&
                                    ` · distance ${Math.round(evidence.distance_meters)} m`}
                                  {typeof evidence.same_road === 'boolean' &&
                                    ` · same road: ${evidence.same_road ? 'yes' : 'no'}`}
                                </p>
                                {Array.isArray(evidence.shared_tokens) &&
                                  evidence.shared_tokens.length > 0 && (
                                    <p className="mt-1 text-slate-500">
                                      Shared keywords: {evidence.shared_tokens.join(', ')}
                                    </p>
                                  )}
                              </div>
                            </div>
                            {(member.ai_analysis?.image_findings ?? []).length > 0 && (
                              <ul className="mt-2 space-y-1 text-xs text-slate-600">
                                {(member.ai_analysis?.image_findings ?? []).map((finding, index) => (
                                  <li
                                    key={index}
                                    className="rounded-lg border border-slate-200 bg-white p-2"
                                  >
                                    <span className="font-semibold text-slate-800">
                                      {finding.detected_issue || 'Visual finding'}
                                    </span>{' '}
                                    · {finding.estimated_severity || 'unknown'} severity · confidence{' '}
                                    {formatPercent(finding.confidence)}
                                    {finding.visual_evidence ? ` — ${finding.visual_evidence}` : ''}
                                  </li>
                                ))}
                              </ul>
                            )}
                          </article>
                        )
                      })}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}

          {groupItems.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white px-5 py-8 text-center text-sm text-slate-500">
              No complaint groups have been formed yet. AI groups complaints only when semantic
              compatibility and location/road criteria both agree.
            </div>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {groupItems.map((group) => (
                <article
                  key={group.id}
                  className={`rounded-2xl border bg-white p-5 ${
                    selectedGroupId === group.id ? 'border-violet-300 ring-2 ring-violet-100' : 'border-slate-200'
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <h3 className="text-base font-bold text-slate-950">{group.group_title}</h3>
                    <AiBadge>{labels.ai_findings}</AiBadge>
                  </div>
                  {group.group_description && (
                    <p className="mt-1 text-sm leading-6 text-slate-600">{group.group_description}</p>
                  )}
                  <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-600">
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                      {group.member_count} report{group.member_count === 1 ? '' : 's'}
                    </span>
                    {group.road_segment && (
                      <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                        Road: {group.road_segment}
                      </span>
                    )}
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1">
                      AI grouping confidence {formatPercent(group.grouping_confidence)}
                    </span>
                    {group.ai_generated && (
                      <span className="rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-violet-800">
                        AI-generated group
                      </span>
                    )}
                  </div>
                  <div className="mt-2">
                    <RiskSummaryChips summary={group.risk_summary} />
                  </div>
                  {group.grouping_explanation && (
                    <p className="mt-2 text-xs leading-5 text-slate-500">{group.grouping_explanation}</p>
                  )}
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs text-slate-400">
                      Updated {formatDateTime(group.updated_at)}
                    </span>
                    <button
                      type="button"
                      onClick={() => void openGroup(group.id)}
                      className="inline-flex min-h-9 items-center rounded-lg border border-violet-200 bg-violet-50 px-3 text-xs font-semibold text-violet-800 hover:bg-violet-100"
                    >
                      View group details
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  )
}

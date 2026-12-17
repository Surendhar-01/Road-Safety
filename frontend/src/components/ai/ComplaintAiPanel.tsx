import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  Bot,
  Clock,
  Image as ImageIcon,
  Info,
  Layers,
  RefreshCw,
  ShieldAlert,
  Sparkles,
} from 'lucide-react'
import { getErrorMessage } from '../../services/api'
import {
  getComplaintAiAnalysis,
  triggerComplaintAiAnalysis,
} from '../../services/ai'
import type {
  AiComplaintAnalysisResponse,
  AiStatus,
} from '../../types/ai'
import { ErrorState } from '../ErrorState'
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
} from './AiUi'
import { DEFAULT_AI_LABELS, formatDateTime, formatPercent } from '../../utils/ai'

type ViewerRole = 'citizen' | 'authority' | 'admin'

const POLL_INTERVAL_MS = 4000
const MAX_POLLS = 120

function factorValue(value: unknown): string {
  if (value == null) return '—'
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(2)
  if (Array.isArray(value)) return value.join(', ') || '—'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function detailLink(role: ViewerRole, complaintId: string): string | null {
  if (role === 'authority') return `/authority/reports/${complaintId}`
  if (role === 'admin') return `/admin/reports/${complaintId}`
  return null
}

export function ComplaintAiPanel({
  token,
  complaintId,
  role,
}: {
  token: string
  complaintId: string
  role: ViewerRole
}) {
  // This panel is mounted with key={complaintId} by the parent page, so state
  // resets naturally when moving between complaints.
  const [data, setData] = useState<AiComplaintAnalysisResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [triggering, setTriggering] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const pollCountRef = useRef(0)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    getComplaintAiAnalysis(token, complaintId)
      .then((result) => {
        if (cancelled) return
        setData(result)
        setLoadError('')
        setLoading(false)
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setLoadError(getErrorMessage(requestError, 'Could not load AI analysis.'))
        setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, complaintId, refreshKey])

  useEffect(() => {
    if (!data) return
    if (data.status !== 'pending' && data.status !== 'processing') return
    if (pollCountRef.current >= MAX_POLLS) return
    const timer = window.setTimeout(() => {
      pollCountRef.current += 1
      setRefreshKey((key) => key + 1)
    }, POLL_INTERVAL_MS)
    return () => window.clearTimeout(timer)
  }, [data, refreshKey])

  const handleTrigger = async () => {
    if (!token || triggering) return
    setTriggering(true)
    setActionError('')
    setNotice('')
    try {
      const result = await triggerComplaintAiAnalysis(token, complaintId)
      setNotice(result.message)
      pollCountRef.current = 0
      // Give the background worker a brief moment to move the job to processing
      // before the first refresh; polling then continues automatically.
      await new Promise((resolve) => window.setTimeout(resolve, 1200))
      setRefreshKey((key) => key + 1)
    } catch (requestError: unknown) {
      setActionError(getErrorMessage(requestError, 'Could not schedule AI analysis.'))
    } finally {
      setTriggering(false)
    }
  }

  const status: AiStatus = data?.status ?? 'pending'
  const analysis = data?.analysis ?? null
  const risk = data?.risk_assessment ?? null
  const group = data?.related_group ?? null
  const labels = data?.labels ?? DEFAULT_AI_LABELS
  const text = analysis?.text ?? {}
  const imageFindings = analysis?.image_findings ?? []
  const metadata = analysis?.model_metadata ?? {}
  const isWorking = status === 'pending' || status === 'processing'
  const isCompleted = status === 'completed' && analysis !== null

  return (
    <section className="rounded-2xl border border-violet-200 bg-white p-5" aria-label="AI analysis">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-900">
              <Bot size={20} className="text-violet-600" aria-hidden="true" />
              AI complaint analysis
            </h2>
            {data && <AiStatusBadge status={status} />}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Preliminary AI-generated insights. The original complaint and evidence images are never
            modified.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setRefreshKey((key) => key + 1)}
            className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw size={15} aria-hidden="true" /> Refresh
          </button>
          <button
            type="button"
            onClick={() => void handleTrigger()}
            disabled={triggering}
            className="inline-flex min-h-10 items-center gap-2 rounded-xl bg-violet-600 px-3 text-sm font-semibold text-white hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Sparkles size={15} aria-hidden="true" />
            {triggering
              ? 'Scheduling...'
              : status === 'failed'
                ? 'Retry AI analysis'
                : status === 'completed'
                  ? 'Re-run AI analysis'
                  : 'Run AI analysis'}
          </button>
        </div>
      </div>

      <AiSourceLegend labels={labels} className="mt-4" />

      {notice && (
        <p className="mt-3 rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800" role="status">
          {notice}
        </p>
      )}
      {actionError && (
        <div className="mt-3">
          <ErrorState message={actionError} />
        </div>
      )}
      {loadError && !data && (
        <div className="mt-4">
          <ErrorState message={loadError} />
        </div>
      )}

      {loading && !data && (
        <div className="mt-4 flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600" role="status">
          <RefreshCw size={16} className="animate-spin" aria-hidden="true" /> Loading AI analysis...
        </div>
      )}

      {data && isWorking && (
        <div className="mt-4 flex items-start gap-3 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900">
          <Clock size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
          <div>
            <p className="font-semibold">
              {status === 'pending' ? 'AI analysis is queued' : 'AI analysis is in progress'}
            </p>
            <p className="mt-1 text-blue-800">
              Processing runs in the background, so your complaint was saved without waiting. This
              panel refreshes automatically.
            </p>
            {data.job && (
              <p className="mt-1 text-xs text-blue-700">
                Attempt {data.job.attempts || 1} · started {formatDateTime(data.job.started_at || data.job.created_at)}
              </p>
            )}
          </div>
        </div>
      )}

      {data && status === 'failed' && (
        <div className="mt-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          <div className="flex items-start gap-3">
            <ShieldAlert size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">AI analysis could not be completed</p>
              <p className="mt-1">
                {data.job?.error_message || analysis?.error_message || 'AI processing failed. Please retry.'}
              </p>
              {data.job?.error_code && (
                <p className="mt-1 text-xs text-red-700">
                  Reason code: <span className="font-mono">{data.job.error_code}</span>
                  {data.job.attempts ? ` · attempts: ${data.job.attempts}` : ''}
                </p>
              )}
              <p className="mt-2 text-xs text-red-700">
                The complaint itself is saved. Use “Retry AI analysis” to run processing again.
              </p>
            </div>
          </div>
        </div>
      )}

      {isCompleted && analysis && (
        <div className="mt-5 space-y-5">
          {analysis.human_review_required && (
            <div className="flex flex-wrap items-center gap-2">
              <PreliminaryTag />
              <span className="text-xs text-slate-500">This analysis is flagged for human review.</span>
            </div>
          )}

          {/* AI text understanding */}
          <div className="rounded-2xl border border-slate-200 bg-slate-50/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Sparkles size={15} className="text-violet-600" aria-hidden="true" />
                AI summary
              </h3>
              <AiBadge>{labels.ai_findings}</AiBadge>
            </div>
            {text.summary ? (
              <p className="mt-3 text-sm leading-6 text-slate-700">{text.summary}</p>
            ) : (
              <p className="mt-3 text-sm text-slate-500">No AI summary was saved.</p>
            )}
            <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs text-slate-500">AI-detected main issue</dt>
                <dd className="mt-1 font-medium text-slate-900">{text.main_issue || '—'}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">AI issue category</dt>
                <dd className="mt-1 font-medium text-slate-900">{text.issue_category || '—'}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Shared risk theme</dt>
                <dd className="mt-1 font-medium text-slate-900">{text.shared_risk_theme || '—'}</dd>
              </div>
              <div>
                <ConfidenceBar value={text.confidence} label="AI text-understanding confidence" />
              </div>
            </dl>
            <div className="mt-3 grid gap-3 text-sm">
              {(text.keywords ?? []).length > 0 && (
                <div>
                  <p className="mb-1 text-xs text-slate-500">AI keywords</p>
                  <ChipList items={text.keywords} tone="violet" />
                </div>
              )}
              {(text.road_users ?? []).length > 0 && (
                <div>
                  <p className="mb-1 text-xs text-slate-500">Road users mentioned / implied</p>
                  <ChipList items={text.road_users} />
                </div>
              )}
              {(text.risk_indicators ?? []).length > 0 && (
                <div>
                  <p className="mb-1 text-xs text-slate-500">AI risk indicators</p>
                  <ChipList items={text.risk_indicators} tone="amber" />
                </div>
              )}
              {(text.secondary_issues ?? []).length > 0 && (
                <div>
                  <p className="mb-1 text-xs text-slate-500">Secondary issues</p>
                  <ChipList items={text.secondary_issues} />
                </div>
              )}
              {(text.location_references ?? []).length > 0 && (
                <div>
                  <p className="mb-1 text-xs text-slate-500">Location references found in text</p>
                  <ChipList items={text.location_references} />
                </div>
              )}
            </div>
          </div>

          {/* AI visual findings */}
          <div className="rounded-2xl border border-slate-200 bg-slate-50/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <ImageIcon size={15} className="text-violet-600" aria-hidden="true" />
                AI visual findings
                <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs font-medium text-slate-700">
                  {imageFindings.length}
                </span>
              </h3>
              <AiBadge>{labels.ai_findings}</AiBadge>
            </div>
            {imageFindings.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">
                No visual findings are available. This can happen when no photograph is attached or
                when an image could not be analyzed; text analysis still works without photographs.
              </p>
            ) : (
              <div className="mt-3 space-y-3">
                {imageFindings.map((finding, index) => (
                  <article
                    key={`${finding.evidence_id ?? 'finding'}-${index}`}
                    className="rounded-xl border border-slate-200 bg-white p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h4 className="text-sm font-semibold text-slate-900">
                        {finding.detected_issue || 'Visual observation'}
                      </h4>
                      <div className="flex flex-wrap items-center gap-2">
                        <SeverityBadge severity={finding.estimated_severity} />
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                          AI confidence {formatPercent(finding.confidence)}
                        </span>
                      </div>
                    </div>
                    {finding.description && (
                      <p className="mt-2 text-sm leading-6 text-slate-600">{finding.description}</p>
                    )}
                    {finding.visual_evidence && (
                      <p className="mt-2 rounded-lg border border-slate-100 bg-slate-50 p-2 text-xs leading-5 text-slate-600">
                        <span className="font-semibold text-slate-700">Visible evidence noted by AI: </span>
                        {finding.visual_evidence}
                      </p>
                    )}
                    {(finding.limitations ?? []).length > 0 && (
                      <div className="mt-2">
                        <p className="text-xs font-medium text-slate-500">AI limitations</p>
                        <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-slate-600">
                          {finding.limitations.map((limitation, limitationIndex) => (
                            <li key={limitationIndex}>{limitation}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    <div className="mt-2 flex flex-wrap gap-2">
                      {finding.additional_evidence_required && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">
                          <AlertTriangle size={12} aria-hidden="true" /> Additional evidence required
                        </span>
                      )}
                      {finding.image_quality?.very_dark && (
                        <span className="inline-flex rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                          Low-light image
                        </span>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            )}
            <p className="mt-3 text-xs text-slate-500">
              Visual findings describe only what the AI model could see. A dark or unclear photo is
              not proof of a defect such as a broken streetlight.
            </p>
          </div>

          {/* AI preliminary risk assessment */}
          <div className="rounded-2xl border border-slate-200 bg-slate-50/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <ShieldAlert size={15} className="text-violet-600" aria-hidden="true" />
                AI preliminary risk assessment
              </h3>
              <AiBadge>{labels.ai_findings}</AiBadge>
            </div>
            {risk ? (
              <div className="mt-3 space-y-3">
                <div className="flex flex-wrap items-center gap-4">
                  <div className="flex items-baseline gap-1">
                    <span className="text-4xl font-bold text-slate-950">{risk.risk_score ?? '—'}</span>
                    <span className="text-sm text-slate-500">/ 100</span>
                  </div>
                  <RiskLevelBadge level={risk.risk_level} />
                  <span className="text-xs text-slate-500">
                    AI confidence {formatPercent(risk.confidence)}
                    {risk.human_review_required ? ' · human review required' : ''}
                  </span>
                </div>
                {risk.explanation && (
                  <p className="text-sm leading-6 text-slate-700">{risk.explanation}</p>
                )}
                {(risk.missing_information ?? []).length > 0 && (
                  <div>
                    <p className="text-xs font-semibold text-slate-600">Missing or limited information</p>
                    <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-slate-600">
                      {risk.missing_information.map((item, index) => (
                        <li key={index}>{item}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="flex flex-wrap gap-2 text-xs text-slate-600">
                  <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                    Based on {risk.supporting_complaint_count || 1} independent observation
                    {(risk.supporting_complaint_count || 1) === 1 ? '' : 's'}
                  </span>
                  {risk.assessed_at && (
                    <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                      Assessed {formatDateTime(risk.assessed_at)}
                    </span>
                  )}
                </div>
                {(risk.supporting_image_findings ?? []).length > 0 && (
                  <details className="rounded-xl border border-slate-200 bg-white p-3">
                    <summary className="cursor-pointer text-sm font-medium text-slate-700">
                      Supporting AI visual evidence ({risk.supporting_image_findings?.length})
                    </summary>
                    <ul className="mt-2 space-y-2 text-xs text-slate-600">
                      {(risk.supporting_image_findings ?? []).map((finding, index) => (
                        <li key={index} className="rounded-lg border border-slate-100 bg-slate-50 p-2">
                          <span className="font-semibold text-slate-800">
                            {finding.detected_issue || 'Visual finding'}
                          </span>{' '}
                          · {finding.estimated_severity || 'unknown'} severity · confidence{' '}
                          {formatPercent(finding.confidence)}
                          {finding.visual_evidence ? ` — ${finding.visual_evidence}` : ''}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                {role !== 'citizen' && (risk.supporting_complaints ?? []).length > 0 && (
                  <div>
                    <p className="text-xs font-semibold text-slate-600">
                      Supporting complaints (AI risk basis)
                    </p>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {(risk.supporting_complaints ?? []).map((id) => {
                        const href = detailLink(role, id)
                        return href ? (
                          <Link
                            key={id}
                            to={href}
                            className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-1 font-mono text-[11px] text-blue-700 hover:bg-blue-100"
                          >
                            {id.slice(0, 8)}…
                          </Link>
                        ) : (
                          <span key={id} className="font-mono text-[11px] text-slate-600">
                            {id.slice(0, 8)}…
                          </span>
                        )
                      })}
                    </div>
                  </div>
                )}
                {role !== 'citizen' && risk.factors && (
                  <details className="rounded-xl border border-slate-200 bg-white p-3">
                    <summary className="cursor-pointer text-sm font-medium text-slate-700">
                      AI scoring factors
                    </summary>
                    <dl className="mt-2 grid gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
                      {Object.entries(risk.factors).map(([key, value]) => (
                        <div key={key} className="flex justify-between gap-2 border-b border-slate-100 py-1">
                          <dt className="text-slate-500">{key.replaceAll('_', ' ')}</dt>
                          <dd className="text-right font-medium text-slate-700">{factorValue(value)}</dd>
                        </div>
                      ))}
                    </dl>
                  </details>
                )}
                <AiDisclaimer text={risk.disclaimer || labels.risk_disclaimer} />
              </div>
            ) : (
              <p className="mt-3 text-sm text-slate-500">
                No preliminary risk assessment has been stored for this complaint yet.
              </p>
            )}
          </div>

          {/* Related complaint group */}
          <div className="rounded-2xl border border-slate-200 bg-slate-50/60 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Layers size={15} className="text-violet-600" aria-hidden="true" />
                Related complaint group
              </h3>
              <AiBadge>{labels.ai_findings}</AiBadge>
            </div>
            {group ? (
              <div className="mt-3 space-y-3">
                <div>
                  <p className="text-base font-semibold text-slate-900">{group.group_title}</p>
                  {group.group_description && (
                    <p className="mt-1 text-sm leading-6 text-slate-600">{group.group_description}</p>
                  )}
                </div>
                <div className="flex flex-wrap gap-2 text-xs text-slate-600">
                  <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                    {group.member_count} report{group.member_count === 1 ? '' : 's'} in group
                  </span>
                  {group.shared_risk_theme && (
                    <span className="rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-violet-800">
                      Shared theme: {group.shared_risk_theme}
                    </span>
                  )}
                  {group.road_segment && (
                    <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                      Road: {group.road_segment}
                    </span>
                  )}
                  {group.grouping_confidence != null && (
                    <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                      AI grouping confidence {formatPercent(group.grouping_confidence)}
                    </span>
                  )}
                </div>
                {group.grouping_confidence != null && (
                  <ConfidenceBar value={group.grouping_confidence} label="AI grouping confidence" />
                )}
                {group.own_membership && (
                  <p className="text-xs text-slate-500">
                    Your report was linked with confidence{' '}
                    {formatPercent(group.own_membership.confidence_score)}. Grouping requires both
                    semantic compatibility and location proximity.
                  </p>
                )}
                {role === 'citizen' && (
                  <p className="flex items-start gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-600">
                    <Info size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
                    For privacy, other citizens’ reports are not shown. Only aggregate group
                    information and your own report’s membership are displayed.
                  </p>
                )}
                {role !== 'citizen' && group.grouping_explanation && (
                  <p className="rounded-xl border border-slate-200 bg-white p-3 text-xs leading-5 text-slate-600">
                    <span className="font-semibold text-slate-700">Grouping explanation: </span>
                    {group.grouping_explanation}
                  </p>
                )}
                {role !== 'citizen' && (group.members ?? []).length > 0 && (
                  <div>
                    <p className="text-xs font-semibold text-slate-600">Group members</p>
                    <ul className="mt-2 space-y-2">
                      {(group.members ?? []).map((member) => {
                        const href = detailLink(role, member.complaint_id)
                        const title = member.complaint?.title || `Complaint ${member.complaint_id.slice(0, 8)}…`
                        return (
                          <li
                            key={member.complaint_id}
                            className="rounded-xl border border-slate-200 bg-white p-3 text-sm"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="min-w-0">
                                {href ? (
                                  <Link to={href} className="font-medium text-blue-700 hover:underline">
                                    {title}
                                  </Link>
                                ) : (
                                  <span className="font-medium text-slate-800">{title}</span>
                                )}
                                <p className="mt-0.5 text-xs text-slate-500">
                                  {member.complaint?.category || 'Uncategorised'} ·{' '}
                                  {member.complaint?.severity || 'unknown'} severity ·{' '}
                                  {member.complaint?.status?.replaceAll('_', ' ') || 'unknown status'}
                                </p>
                              </div>
                              <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-600">
                                Link confidence {formatPercent(member.confidence_score)}
                              </span>
                            </div>
                            {member.grouping_evidence && typeof member.grouping_evidence === 'object' && (
                              <p className="mt-2 text-xs leading-5 text-slate-600">
                                {typeof member.grouping_evidence.explanation === 'string'
                                  ? member.grouping_evidence.explanation
                                  : typeof member.grouping_evidence.reason === 'string'
                                    ? member.grouping_evidence.reason
                                    : null}
                              </p>
                            )}
                          </li>
                        )
                      })}
                    </ul>
                  </div>
                )}
                {role !== 'citizen' && group.risk_summary && (
                  <div className="flex flex-wrap gap-2 text-xs text-slate-600">
                    <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                      Highest group risk:{' '}
                      {group.risk_summary.highest_level
                        ? group.risk_summary.highest_level
                        : 'not assessed'}
                    </span>
                    <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                      Max score {group.risk_summary.max_score ?? '—'} · avg{' '}
                      {group.risk_summary.average_score ?? '—'}
                    </span>
                  </div>
                )}
              </div>
            ) : (
              <p className="mt-3 text-sm text-slate-500">
                No related complaint group has been formed for this report. Complaints are only
                grouped when AI semantic compatibility and location/road criteria both agree;
                nearby unrelated issues stay separate.
              </p>
            )}
          </div>

          <p className="text-xs text-slate-500">
            AI models: {metadata.text_provider || 'Groq'} {metadata.text_model || ''} ·{' '}
            {metadata.image_provider || 'OpenAI'} {metadata.image_model || ''} ·{' '}
            {metadata.embedding_provider || 'Sentence Transformers'} {metadata.embedding_model || ''}
            {analysis.analyzed_at ? ` · analyzed ${formatDateTime(analysis.analyzed_at)}` : ''}
          </p>
        </div>
      )}
    </section>
  )
}

import { useState } from 'react'
import {
  Bot,
  Camera,
  ClipboardList,
  FileImage,
  History,
  Layers,
  MapPin,
  MessageSquareText,
  ShieldAlert,
  UserRound,
} from 'lucide-react'
import type {
  DiscoveryEvidenceSummary,
  EvidenceRequest,
  EvidenceSubmission,
  InvestigationAction,
  InvestigationDetailResponse,
  RiskLabels,
} from '../../types/risks'
import { DEFAULT_RISK_LABELS } from '../../types/risks'
import { formatDateTime, formatPercent } from '../../utils/ai'
import { RiskLevelBadge } from '../ai/AiUi'
import {
  DiscoveryStatusBadge,
  EvidenceDisciplinePanel,
  EvidenceRequestStatusBadge,
  RiskScoreMeter,
  SubmissionStatusBadge,
} from './RiskUi'

const ACTION_LABELS: Record<string, string> = {
  proposed: 'Investigation proposed by AI',
  approved: 'Investigation approved',
  rejected: 'Investigation proposal rejected',
  assigned: 'Investigation assigned',
  started: 'Investigation started',
  status_changed: 'Investigation status changed',
  completed: 'Investigation completed',
  conclusion_recorded: 'Conclusion recorded',
  evidence_request_published: 'Evidence request published',
  evidence_request_expired: 'Evidence request expired',
  evidence_submitted: 'Citizen evidence submitted',
  evidence_reviewed: 'Evidence submission reviewed',
}

export function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action.replaceAll('_', ' ')
}

function detailPairs(details: Record<string, unknown>): Array<[string, string]> {
  if (!details) return []
  const pairs: Array<[string, string]> = []
  for (const [key, value] of Object.entries(details)) {
    if (value == null || value === '' || typeof value === 'object') continue
    if (key === 'risk_discovery_id' || key === 'supporting_group_id') continue
    pairs.push([key.replaceAll('_', ' '), String(value)])
  }
  return pairs
}

export function AuditTrail({ actions }: { actions?: InvestigationAction[] }) {
  const items = actions ?? []
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Investigation audit trail">
      <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
        <History size={16} className="text-slate-500" aria-hidden="true" /> Audit trail
      </h3>
      <p className="mt-1 text-xs text-slate-500">
        Recorded workflow actions and decisions. Citizen evidence submissions are recorded here without
        exposing private evidence content.
      </p>
      {items.length === 0 ? (
        <p className="mt-3 text-sm text-slate-500">No audit actions recorded yet.</p>
      ) : (
        <ol className="mt-3 space-y-2">
          {items.map((action) => (
            <li key={action.id} className="rounded-xl border border-slate-100 bg-slate-50 p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="text-sm font-semibold text-slate-800">{actionLabel(action.action)}</p>
                <time className="text-xs text-slate-500">{formatDateTime(action.created_at)}</time>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                {action.actor
                  ? `${action.actor.full_name || 'User'}${action.actor.role ? ` · ${action.actor.role}` : ''}`
                  : 'System / AI'}
              </p>
              {action.reason && (
                <p className="mt-1 text-xs text-slate-700">
                  <span className="font-semibold">Reason:</span> {action.reason}
                </p>
              )}
              {detailPairs(action.details).length > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {detailPairs(action.details).map(([key, value]) => (
                    <span
                      key={key}
                      className="max-w-full truncate rounded-full border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-600"
                      title={value}
                    >
                      <span className="capitalize">{key}:</span> {value}
                    </span>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function SubmissionReviewRow({
  submission,
  canReview,
  onReview,
  busy,
}: {
  submission: EvidenceSubmission
  canReview: boolean
  onReview?: (
    submission: EvidenceSubmission,
    payload: { status: 'under_review' | 'accepted' | 'rejected'; review_notes?: string },
  ) => Promise<void> | void
  busy: boolean
}) {
  const currentReviewStatus: 'under_review' | 'accepted' | 'rejected' =
    submission.status === 'accepted' || submission.status === 'rejected'
      ? submission.status
      : 'under_review'
  const [status, setStatus] = useState<'under_review' | 'accepted' | 'rejected'>(currentReviewStatus)
  const [notes, setNotes] = useState(submission.review_notes ?? '')

  return (
    <article className="rounded-xl border border-slate-200 bg-white p-3 sm:p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-semibold text-slate-800">
            Citizen submission
            {submission.submitted_by && (
              <span className="ml-2 font-mono text-[10px] font-normal text-slate-500">
                {submission.submitted_by}
              </span>
            )}
          </p>
          <p className="mt-0.5 text-[11px] text-slate-500">{formatDateTime(submission.created_at)}</p>
        </div>
        <SubmissionStatusBadge status={submission.status} />
      </div>

      {submission.observation && (
        <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{submission.observation}</p>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
        {submission.has_photo ? (
          <>
            <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2 py-0.5 text-violet-800">
              <FileImage size={12} aria-hidden="true" /> {submission.file_type || 'file'} attached
            </span>
            {submission.signed_url ? (
              <a
                href={submission.signed_url}
                target="_blank"
                rel="noopener noreferrer"
                className="font-semibold text-blue-700 hover:underline"
              >
                Open evidence file (temporary signed link)
              </a>
            ) : (
              <span className="text-amber-800">Signed link unavailable — file may be missing</span>
            )}
          </>
        ) : (
          <span className="text-slate-500">Observation only (no file)</span>
        )}
        {submission.latitude != null && submission.longitude != null && (
          <span className="inline-flex items-center gap-1 text-slate-500">
            <MapPin size={12} aria-hidden="true" />
            {submission.latitude.toFixed(4)}, {submission.longitude.toFixed(4)}
          </span>
        )}
        {canReview && submission.consent_given != null && (
          <span className="text-emerald-700">Consent given: {submission.consent_given ? 'yes' : 'no'}</span>
        )}
      </div>

      {(submission.review_notes || submission.reviewed_at) && (
        <p className="mt-2 rounded-lg bg-slate-50 p-2 text-xs text-slate-600">
          {submission.review_notes && (
            <>
              <span className="font-semibold">Review notes:</span> {submission.review_notes}
            </>
          )}
          {submission.reviewed_at && (
            <span className="ml-2 text-slate-400">Reviewed {formatDateTime(submission.reviewed_at)}</span>
          )}
        </p>
      )}

      {canReview && onReview && (
        <form
          className="mt-3 space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3"
          onSubmit={(event) => {
            event.preventDefault()
            void onReview(submission, { status, review_notes: notes })
          }}
        >
          <div className="grid gap-2 sm:grid-cols-[180px_minmax(0,1fr)]">
            <label className="text-xs font-semibold text-slate-700">
              Review decision
              <select
                aria-label="Review status"
                className="mt-1 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-2 text-sm"
                value={status}
                onChange={(event) =>
                  setStatus(event.target.value as 'under_review' | 'accepted' | 'rejected')
                }
              >
                <option value="under_review">Under review</option>
                <option value="accepted">Accepted</option>
                <option value="rejected">Rejected</option>
              </select>
            </label>
            <label className="text-xs font-semibold text-slate-700">
              Review notes (optional)
              <input
                aria-label="Review notes"
                maxLength={2000}
                className="mt-1 min-h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm"
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                placeholder="Reason or note shared with the contributor"
              />
            </label>
          </div>
          <button
            type="submit"
            disabled={busy}
            className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-emerald-600 px-3 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-60"
          >
            {busy ? 'Saving review...' : 'Save review'}
          </button>
        </form>
      )}
    </article>
  )
}

export function EvidenceRequestsReviewList({
  requests,
  canReview = false,
  onReview,
  busySubmissionId = null,
}: {
  requests: EvidenceRequest[]
  canReview?: boolean
  onReview?: (
    submission: EvidenceSubmission,
    payload: { status: 'under_review' | 'accepted' | 'rejected'; review_notes?: string },
  ) => Promise<void> | void
  busySubmissionId?: string | null
}) {
  if (requests.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 text-sm text-slate-500">
        No evidence requests have been published for this investigation yet.
      </div>
    )
  }
  return (
    <div className="space-y-4">
      {requests.map((request) => {
        const submissions = request.submissions ?? []
        return (
          <article key={request.id} className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0">
                <h4 className="text-sm font-bold text-slate-900">
                  {request.requested_evidence_type_label || request.requested_evidence_type}
                </h4>
                <p className="mt-0.5 text-xs text-slate-500">
                  Published {formatDateTime(request.published_at || request.created_at)}
                  {request.requested_by_name ? ` · by ${request.requested_by_name}` : ''}
                </p>
              </div>
              <EvidenceRequestStatusBadge status={request.request_status} />
            </div>
            <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{request.request_description}</p>
            <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-600">
              {request.target_area_label && (
                <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2.5 py-1">
                  <MapPin size={12} aria-hidden="true" /> {request.target_area_label}
                </span>
              )}
              {request.target_area_latitude != null &&
                request.target_area_longitude != null &&
                !(request.target_area_latitude === 0 && request.target_area_longitude === 0) && (
                  <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                    {request.target_area_latitude.toFixed(4)}, {request.target_area_longitude.toFixed(4)}
                  </span>
                )}
              <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                Expires {formatDateTime(request.expires_at)}
              </span>
              <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
                {request.submission_count} submission{request.submission_count === 1 ? '' : 's'}
              </span>
            </div>

            <div className="mt-3 space-y-2">
              <h5 className="text-xs font-semibold text-slate-700">
                Submitted evidence ({submissions.length})
              </h5>
              {submissions.length === 0 ? (
                <p className="text-xs text-slate-500">No citizen submissions yet.</p>
              ) : (
                submissions.map((submission) => (
                  <SubmissionReviewRow
                    key={submission.id}
                    submission={submission}
                    canReview={canReview}
                    onReview={onReview}
                    busy={busySubmissionId === submission.id}
                  />
                ))
              )}
            </div>
          </article>
        )
      })}
    </div>
  )
}

function AiReasoningCard({ detail }: { detail: InvestigationDetailResponse }) {
  const investigation = detail.investigation
  const discovery = detail.risk_discovery
  const labels: RiskLabels = detail.labels ?? DEFAULT_RISK_LABELS
  const missing = investigation.missing_information ?? []
  return (
    <section className="space-y-3 rounded-2xl border border-violet-200 bg-white p-5" aria-label="AI reasoning and missing information">
      <div>
        <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
          <Bot size={16} className="text-violet-600" aria-hidden="true" /> AI reasoning and missing
          information
        </h3>
        <p className="mt-1 text-xs text-slate-500">
          AI suggests investigations and evidence requests only. Authorised authority officers make all
          official decisions.
        </p>
      </div>

      {investigation.investigation_reason && (
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
          <p className="text-xs font-semibold text-slate-600">Why AI suggested an investigation</p>
          <p className="mt-1 text-sm text-slate-700">{investigation.investigation_reason}</p>
        </div>
      )}

      {discovery ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <RiskLevelBadge level={discovery.risk_level} />
            <DiscoveryStatusBadge status={discovery.discovery_status} />
            {discovery.risk_category && (
              <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600">
                {discovery.risk_category}
              </span>
            )}
          </div>
          <RiskScoreMeter score={discovery.risk_score} confidence={discovery.confidence} />
          {discovery.relationship_explanation && (
            <div className="rounded-xl border border-violet-100 bg-violet-50/50 p-3">
              <p className="text-xs font-semibold text-violet-900">Specific cross-complaint connection</p>
              <p className="mt-1 text-sm text-slate-700">{discovery.relationship_explanation}</p>
            </div>
          )}
          {discovery.discovery_explanation && (
            <div className="rounded-xl border border-slate-200 bg-white p-3">
              <p className="text-xs font-semibold text-slate-600">AI-inferred potential risk (hypothesis)</p>
              <p className="mt-1 text-sm text-slate-700">{discovery.discovery_explanation}</p>
            </div>
          )}
        </div>
      ) : (
        <p className="text-sm text-slate-500">No linked risk discovery record was returned.</p>
      )}

      {missing.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-3">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-amber-900">
            <ShieldAlert size={14} aria-hidden="true" /> Missing information / evidence gaps
          </p>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm text-amber-900">
            {missing.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}

      {discovery?.evidence_gaps && discovery.evidence_gaps.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-3">
          <p className="text-xs font-semibold text-amber-900">Discovery evidence gaps</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm text-amber-900">
            {discovery.evidence_gaps.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}

      <p className="text-xs text-slate-500">{labels.preliminary}</p>
    </section>
  )
}

function ComplaintGroupCard({ detail }: { detail: InvestigationDetailResponse }) {
  const group = detail.complaint_group
  if (!group) return null
  const members = group.members ?? []
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Complaint group and citizen reports">
      <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
        <Layers size={16} className="text-violet-600" aria-hidden="true" /> Complaint group and citizen
        reports
      </h3>
      <div className="mt-2 rounded-xl border border-slate-100 bg-slate-50 p-3">
        <p className="text-sm font-semibold text-slate-800">{group.group_title || 'Complaint group'}</p>
        {group.group_description && <p className="mt-1 text-sm text-slate-600">{group.group_description}</p>}
        <div className="mt-2 flex flex-wrap gap-2 text-xs text-slate-600">
          {group.road_segment && (
            <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-2.5 py-1">
              <MapPin size={12} aria-hidden="true" /> {group.road_segment}
            </span>
          )}
          {group.shared_risk_theme && (
            <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
              Theme: {group.shared_risk_theme}
            </span>
          )}
          {group.grouping_confidence != null && (
            <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
              Grouping confidence {formatPercent(group.grouping_confidence)}
            </span>
          )}
          <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1">
            {group.members?.length ?? 0} report{group.members?.length === 1 ? '' : 's'}
          </span>
        </div>
        {group.grouping_explanation && (
          <p className="mt-2 text-xs text-slate-500">{group.grouping_explanation}</p>
        )}
      </div>

      <div className="mt-3 space-y-3">
        {members.map((member) => {
          const complaint = member.complaint
          const analysis = member.ai_analysis
          const text = analysis?.text
          const risk = member.risk_assessment
          return (
            <article key={member.complaint_id} className="rounded-xl border border-slate-200 p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-slate-900">
                    {complaint?.title || 'Reported complaint'}
                  </p>
                  <p className="mt-0.5 text-xs text-slate-500">
                    {[complaint?.category, complaint?.severity ? `${complaint.severity} severity` : null, complaint?.road_name]
                      .filter(Boolean)
                      .join(' · ')}
                    {complaint?.created_at ? ` · ${formatDateTime(complaint.created_at)}` : ''}
                  </p>
                </div>
                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
                  {member.relationship_type || 'grouped'}
                  {member.confidence_score != null
                    ? ` · ${formatPercent(member.confidence_score)} confidence`
                    : ''}
                </span>
              </div>
              {complaint?.description && (
                <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{complaint.description}</p>
              )}
              {complaint?.address && (
                <p className="mt-1 text-xs text-slate-500">Reported address: {complaint.address}</p>
              )}

              {analysis ? (
                <div className="mt-3 space-y-2 rounded-xl border border-violet-100 bg-violet-50/40 p-3">
                  <p className="flex items-center gap-1.5 text-xs font-semibold text-violet-900">
                    <Bot size={13} aria-hidden="true" /> AI text analysis
                    <span className="font-normal text-violet-700">· preliminary</span>
                  </p>
                  {text?.summary || text?.main_issue ? (
                    <p className="text-sm text-slate-700">{text.summary || text.main_issue}</p>
                  ) : (
                    <p className="text-xs text-slate-500">No AI text summary stored.</p>
                  )}
                  {(text?.road_users?.length ?? 0) > 0 && (
                    <p className="text-xs text-slate-600">
                      <strong>Road users:</strong> {text?.road_users?.join(', ')}
                    </p>
                  )}
                  {(text?.risk_indicators?.length ?? 0) > 0 && (
                    <p className="text-xs text-slate-600">
                      <strong>Risk indicators:</strong> {text?.risk_indicators?.join(', ')}
                    </p>
                  )}
                  {(analysis.image_findings?.length ?? 0) > 0 && (
                    <div className="space-y-1.5">
                      <p className="flex items-center gap-1 text-xs font-semibold text-slate-700">
                        <Camera size={12} aria-hidden="true" /> AI image findings
                      </p>
                      {analysis.image_findings.map((finding, index) => (
                        <div
                          key={`${finding.evidence_id ?? 'img'}-${index}`}
                          className="rounded-lg border border-violet-100 bg-white p-2 text-xs text-slate-600"
                        >
                          <p className="font-semibold text-slate-800">
                            {finding.detected_issue || 'Image finding'}
                            <span className="ml-2 font-normal text-slate-500">
                              confidence {formatPercent(finding.confidence)}
                              {finding.estimated_severity ? ` · ${finding.estimated_severity}` : ''}
                            </span>
                          </p>
                          {finding.description && <p className="mt-1">{finding.description}</p>}
                          {finding.visual_evidence && (
                            <p className="mt-1 text-slate-500">Visual evidence: {finding.visual_evidence}</p>
                          )}
                          {finding.additional_evidence_required && (
                            <p className="mt-1 text-amber-800">More evidence required for this image.</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                  {analysis.analyzed_at && (
                    <p className="text-[11px] text-slate-400">Analyzed {formatDateTime(analysis.analyzed_at)}</p>
                  )}
                </div>
              ) : (
                <p className="mt-2 text-xs text-slate-500">No AI analysis stored for this complaint.</p>
              )}

              {risk && (
                <div className="mt-2 flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 p-2 text-xs text-slate-600">
                  <span>Preliminary complaint risk score</span>
                  <strong className="text-slate-800">{risk.risk_score ?? '—'}/100</strong>
                  <RiskLevelBadge level={risk.risk_level} showPreliminary={false} />
                  {risk.missing_information && risk.missing_information.length > 0 && (
                    <span className="w-full text-slate-500">
                      Missing: {risk.missing_information.join('; ')}
                    </span>
                  )}
                </div>
              )}
            </article>
          )
        })}
      </div>
    </section>
  )
}

export function InvestigationInsights({ detail }: { detail: InvestigationDetailResponse }) {
  const discovery = detail.risk_discovery
  const labels = detail.labels ?? DEFAULT_RISK_LABELS
  const summary: DiscoveryEvidenceSummary | null = discovery
    ? discovery.evidence_summary
    : detail.investigation.supporting_evidence
      ? (detail.investigation.supporting_evidence as DiscoveryEvidenceSummary)
      : null
  return (
    <div className="space-y-4">
      <AiReasoningCard detail={detail} />
      {summary && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Evidence discipline">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <ClipboardList size={16} className="text-slate-500" aria-hidden="true" /> Evidence discipline
          </h3>
          <p className="mt-1 text-xs text-slate-500">
            Separates what citizens reported, what AI detected in images, what AI inferred and what has
            been authority-verified.
          </p>
          <div className="mt-3">
            <EvidenceDisciplinePanel summary={summary} labels={labels} />
          </div>
        </section>
      )}
      {discovery?.supporting_ai_findings && discovery.supporting_ai_findings.length > 0 && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Supporting AI findings">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <FileImage size={16} className="text-violet-600" aria-hidden="true" /> Supporting AI image findings
          </h3>
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {discovery.supporting_ai_findings.map((finding, index) => (
              <article key={`${finding.evidence_id ?? 'finding'}-${index}`} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs font-semibold text-slate-800">
                  {finding.detected_issue || 'AI image finding'}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  Confidence {formatPercent(finding.confidence)}
                  {finding.estimated_severity ? ` · ${finding.estimated_severity} severity` : ''}
                  {finding.model ? ` · ${finding.model}` : ''}
                </p>
                {finding.description && <p className="mt-1 text-sm text-slate-700">{finding.description}</p>}
                {finding.visual_evidence && (
                  <p className="mt-1 text-xs text-slate-500">Visual evidence: {finding.visual_evidence}</p>
                )}
              </article>
            ))}
          </div>
        </section>
      )}
      {discovery?.text_findings && discovery.text_findings.length > 0 && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="AI text findings">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <MessageSquareText size={16} className="text-violet-600" aria-hidden="true" /> Supporting AI text
            findings
          </h3>
          <div className="mt-2 space-y-2">
            {discovery.text_findings.map((finding, index) => (
              <article key={`${finding.complaint_id ?? 'text'}-${index}`} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs font-semibold text-slate-800">
                  {finding.main_issue || finding.issue_category || 'AI text finding'}
                  {finding.complaint_id && (
                    <span className="ml-2 font-mono text-[10px] font-normal text-slate-500">
                      {finding.complaint_id}
                    </span>
                  )}
                </p>
                {finding.summary && <p className="mt-1 text-sm text-slate-700">{finding.summary}</p>}
                {(finding.risk_indicators?.length ?? 0) > 0 && (
                  <p className="mt-1 text-xs text-slate-500">
                    Risk indicators: {finding.risk_indicators?.join(', ')}
                  </p>
                )}
              </article>
            ))}
          </div>
        </section>
      )}
      <ComplaintGroupCard detail={detail} />
      {detail.risk_discovery?.supporting_complaints && detail.risk_discovery.supporting_complaints.length > 0 && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Supporting complaints in discovery">
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <UserRound size={16} className="text-slate-500" aria-hidden="true" /> Complaints cited by the
            risk discovery
          </h3>
          <ul className="mt-2 space-y-2">
            {detail.risk_discovery.supporting_complaints.map((complaint) => (
              <li key={complaint.complaint_id} className="rounded-xl border border-slate-100 bg-slate-50 p-3 text-sm">
                <p className="font-semibold text-slate-800">{complaint.title || 'Complaint'}</p>
                <p className="text-xs text-slate-500">
                  {[complaint.category, complaint.severity].filter(Boolean).join(' · ')}
                </p>
                {complaint.description && <p className="mt-1 text-slate-700">{complaint.description}</p>}
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
        <strong>Reviewer note:</strong> AI-inferred risks are hypotheses and must not be treated as facts.
        Authority inspection and recorded conclusions are required before anything is treated as verified.
      </p>
    </div>
  )
}

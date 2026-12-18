import type { ReactNode } from 'react'
import {
  AlertTriangle,
  Bot,
  Camera,
  CheckCircle2,
  ClipboardList,
  Info,
  ShieldCheck,
  UserRound,
} from 'lucide-react'
import type {
  DiscoveryAiFinding,
  DiscoveryEvidenceSummary,
  DiscoveryStatus,
  EvidenceRequestStatus,
  InvestigationStatus,
  RiskLabels,
  RiskLevel,
  SubmissionStatus,
} from '../../types/risks'
import { DEFAULT_RISK_LABELS } from '../../types/risks'
import { formatDateTime, formatPercent } from '../../utils/ai'

const DISCOVERY_STYLES: Record<DiscoveryStatus, string> = {
  pending_review: 'border-slate-200 bg-slate-100 text-slate-700',
  requires_information: 'border-amber-200 bg-amber-50 text-amber-800',
  investigation_proposed: 'border-violet-200 bg-violet-50 text-violet-800',
  under_investigation: 'border-blue-200 bg-blue-50 text-blue-700',
  authority_verified: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  dismissed: 'border-slate-200 bg-slate-50 text-slate-500',
}

export const DISCOVERY_STATUS_LABELS: Record<DiscoveryStatus, string> = {
  pending_review: 'Pending Review',
  requires_information: 'Requires Information',
  investigation_proposed: 'Investigation Proposed',
  under_investigation: 'Under Investigation',
  authority_verified: 'Authority Verified',
  dismissed: 'Dismissed',
}

export function DiscoveryStatusBadge({ status }: { status: DiscoveryStatus | string | null | undefined }) {
  const key = (status ?? 'pending_review') as DiscoveryStatus
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold ${
        DISCOVERY_STYLES[key] ?? DISCOVERY_STYLES.pending_review
      }`}
    >
      {DISCOVERY_STATUS_LABELS[key] ?? key}
    </span>
  )
}

const INVESTIGATION_STYLES: Record<InvestigationStatus, string> = {
  pending_review: 'border-amber-200 bg-amber-50 text-amber-800',
  approved: 'border-sky-200 bg-sky-50 text-sky-800',
  in_progress: 'border-blue-200 bg-blue-50 text-blue-700',
  awaiting_evidence: 'border-violet-200 bg-violet-50 text-violet-800',
  completed: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  rejected: 'border-red-200 bg-red-50 text-red-700',
}

export const INVESTIGATION_STATUS_LABELS: Record<InvestigationStatus, string> = {
  pending_review: 'Pending Review',
  approved: 'Approved',
  in_progress: 'In Progress',
  awaiting_evidence: 'Awaiting Evidence',
  completed: 'Completed',
  rejected: 'Rejected',
}

export function InvestigationStatusBadge({
  status,
}: {
  status: InvestigationStatus | string | null | undefined
}) {
  const key = (status ?? 'pending_review') as InvestigationStatus
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold ${
        INVESTIGATION_STYLES[key] ?? INVESTIGATION_STYLES.pending_review
      }`}
    >
      {INVESTIGATION_STATUS_LABELS[key] ?? key}
    </span>
  )
}

const PRIORITY_STYLES: Record<RiskLevel, string> = {
  low: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  medium: 'border-amber-200 bg-amber-50 text-amber-800',
  high: 'border-orange-200 bg-orange-50 text-orange-800',
  critical: 'border-red-200 bg-red-50 text-red-700',
}

export function PriorityBadge({ priority }: { priority: RiskLevel | string | null | undefined }) {
  const key = (priority ?? 'medium') as RiskLevel
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold ${
        PRIORITY_STYLES[key] ?? PRIORITY_STYLES.medium
      }`}
    >
      {key === 'critical' ? 'Critical priority' : key === 'high' ? 'High priority' : key === 'low' ? 'Low priority' : 'Medium priority'}
    </span>
  )
}

const REQUEST_STYLES: Record<EvidenceRequestStatus, string> = {
  open: 'border-blue-200 bg-blue-50 text-blue-700',
  fulfilled: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  expired: 'border-slate-200 bg-slate-100 text-slate-500',
  cancelled: 'border-slate-200 bg-slate-100 text-slate-500',
}

export function EvidenceRequestStatusBadge({
  status,
}: {
  status: EvidenceRequestStatus | string | null | undefined
}) {
  const key = (status ?? 'open') as EvidenceRequestStatus
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold capitalize ${
        REQUEST_STYLES[key] ?? REQUEST_STYLES.open
      }`}
    >
      {key}
    </span>
  )
}

const SUBMISSION_STYLES: Record<SubmissionStatus, string> = {
  submitted: 'border-slate-200 bg-slate-100 text-slate-700',
  under_review: 'border-amber-200 bg-amber-50 text-amber-800',
  accepted: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  rejected: 'border-red-200 bg-red-50 text-red-700',
}

const SUBMISSION_LABELS: Record<SubmissionStatus, string> = {
  submitted: 'Submitted',
  under_review: 'Under review',
  accepted: 'Accepted',
  rejected: 'Rejected',
}

export function SubmissionStatusBadge({
  status,
}: {
  status: SubmissionStatus | string | null | undefined
}) {
  const key = (status ?? 'submitted') as SubmissionStatus
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold ${
        SUBMISSION_STYLES[key] ?? SUBMISSION_STYLES.submitted
      }`}
    >
      {SUBMISSION_LABELS[key] ?? key}
    </span>
  )
}

export function RiskScoreMeter({
  score,
  confidence,
}: {
  score: number | null | undefined
  confidence: number | null | undefined
}) {
  const scorePct = Math.round(Math.max(0, Math.min(100, score ?? 0)))
  const confPct = Math.round(Math.max(0, Math.min(1, confidence ?? 0)) * 100)
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <div>
        <div className="flex items-center justify-between text-xs text-slate-500">
          <span>Preliminary AI risk score</span>
          <span className="font-semibold text-slate-800">{score == null ? '—' : `${scorePct}/100`}</span>
        </div>
        <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
          <div className="h-full rounded-full bg-orange-500" style={{ width: `${scorePct}%` }} />
        </div>
      </div>
      <div>
        <div className="flex items-center justify-between text-xs text-slate-500">
          <span>AI confidence</span>
          <span className="font-semibold text-slate-800">{confidence == null ? '—' : formatPercent(confidence)}</span>
        </div>
        <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
          <div className="h-full rounded-full bg-violet-500" style={{ width: `${confPct}%` }} />
        </div>
      </div>
    </div>
  )
}

export function RiskDiscoveryDisclaimer({ labels }: { labels?: RiskLabels }) {
  const text = labels ?? DEFAULT_RISK_LABELS
  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
      <p className="flex items-start gap-2">
        <AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
        <span>
          <strong>Preliminary AI output.</strong> {text.disclaimer} {text.no_official_decision}
        </span>
      </p>
    </div>
  )
}

function asText(value: unknown): string | null {
  if (value == null) return null
  if (typeof value === 'string') return value.trim() || null
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return null
}

function DisciplineBlock({
  icon,
  titleClass,
  title,
  badge,
  children,
}: {
  icon: ReactNode
  titleClass: string
  title: string
  badge?: string
  children: ReactNode
}) {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className={`flex items-center gap-2 text-sm font-bold ${titleClass}`}>
          {icon}
          {title}
        </h4>
        {badge && (
          <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600">
            {badge}
          </span>
        )}
      </div>
      <div className="mt-3 space-y-2 text-sm text-slate-700">{children}</div>
    </section>
  )
}

export function EvidenceDisciplinePanel({
  summary,
  labels,
}: {
  summary?: DiscoveryEvidenceSummary | null
  labels?: RiskLabels
}) {
  const text = labels ?? DEFAULT_RISK_LABELS
  const discipline = summary?.discipline
  if (!discipline) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-4 text-sm text-slate-500">
        Evidence details are not available for this discovery.
      </div>
    )
  }

  const reported = discipline.reported_observations
  const detected = discipline.ai_detected_findings
  const inferred = discipline.ai_inferred_risks
  const verified = discipline.authority_verified_findings

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600">
          <Info size={13} aria-hidden="true" /> Evidence discipline separates observations, AI findings,
          hypotheses and verified findings
        </span>
        {summary?.model && (
          <span className="rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs text-violet-800">
            Model: {summary.model}
          </span>
        )}
        {summary?.analyzed_at && (
          <span className="rounded-full border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600">
            Analyzed {formatDateTime(summary.analyzed_at)}
          </span>
        )}
        {summary?.evidence_sufficient === false && (
          <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800">
            Insufficient evidence — information required
          </span>
        )}
      </div>

      <DisciplineBlock
        icon={<UserRound size={15} className="text-blue-600" aria-hidden="true" />}
        titleClass="text-blue-800"
        title={text.reported_observations}
        badge="Citizen-reported · unverified"
      >
        {typeof reported === 'string' ? (
          <p className="text-slate-600">{reported}</p>
        ) : Array.isArray(reported) && reported.length > 0 ? (
          <ul className="space-y-2">
            {reported.map((item, index) => (
              <li key={`${item.complaint_id ?? 'obs'}-${index}`} className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                <p className="text-xs font-semibold text-slate-800">
                  {item.title || 'Reported observation'}
                  <span className="ml-2 font-mono text-[10px] font-normal text-slate-500">
                    {item.complaint_id}
                  </span>
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {[item.category, item.severity ? `${item.severity} severity` : null, item.road_name]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
                {item.description && <p className="mt-1 text-sm text-slate-700">{item.description}</p>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-slate-500">No citizen-reported observations are attached.</p>
        )}
      </DisciplineBlock>

      <DisciplineBlock
        icon={<Camera size={15} className="text-violet-600" aria-hidden="true" />}
        titleClass="text-violet-800"
        title={text.ai_detected_findings}
        badge="AI-detected · from submitted images"
      >
        {typeof detected === 'string' ? (
          <p className="text-slate-600">{detected}</p>
        ) : Array.isArray(detected) && detected.length > 0 ? (
          <ul className="space-y-2">
            {(detected as DiscoveryAiFinding[]).map((finding, index) => (
              <li
                key={`${finding.evidence_id ?? 'finding'}-${index}`}
                className="rounded-lg border border-slate-100 bg-slate-50 p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-semibold text-slate-800">
                    {finding.detected_issue || 'AI image finding'}
                  </p>
                  <span className="text-[11px] text-slate-500">
                    Confidence {formatPercent(finding.confidence)}
                    {finding.estimated_severity ? ` · ${finding.estimated_severity} severity` : ''}
                  </span>
                </div>
                {finding.description && <p className="mt-1 text-sm text-slate-700">{finding.description}</p>}
                {finding.visual_evidence && (
                  <p className="mt-1 text-xs text-slate-500">Visual evidence: {finding.visual_evidence}</p>
                )}
                {finding.limitations && finding.limitations.length > 0 && (
                  <p className="mt-1 text-xs text-amber-800">
                    Limitations: {finding.limitations.join('; ')}
                  </p>
                )}
                <p className="mt-1 text-[11px] text-slate-400">
                  {[finding.model ? `Model: ${finding.model}` : null, finding.complaint_id ? `Report: ${finding.complaint_id}` : null]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-slate-500">No AI image findings are attached to this discovery.</p>
        )}
      </DisciplineBlock>

      <DisciplineBlock
        icon={<Bot size={15} className="text-violet-600" aria-hidden="true" />}
        titleClass="text-violet-800"
        title={text.ai_inferred_risks}
        badge="AI hypothesis · not a fact"
      >
        {typeof inferred === 'string' ? (
          <p className="text-slate-600">{inferred}</p>
        ) : Array.isArray(inferred) && inferred.length > 0 ? (
          <ul className="space-y-2">
            {inferred.map((item, index) => (
              <li key={`inferred-${index}`} className="rounded-lg border border-violet-100 bg-violet-50/50 p-3">
                {asText(item.title) && (
                  <p className="text-xs font-semibold text-slate-800">{asText(item.title)}</p>
                )}
                {asText(item.description) && (
                  <p className="mt-1 text-sm text-slate-700">{asText(item.description)}</p>
                )}
                {asText(item.relationship_explanation) && (
                  <p className="mt-2 text-xs text-slate-600">
                    <strong>Connection between reports:</strong> {asText(item.relationship_explanation)}
                  </p>
                )}
                {asText(item.discovery_explanation) && (
                  <p className="mt-1 text-xs text-slate-600">
                    <strong>AI-inferred risk:</strong> {asText(item.discovery_explanation)}
                  </p>
                )}
                <p className="mt-2 text-[11px] font-medium text-violet-800">
                  Preliminary hypothesis — requires authority verification.
                </p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-slate-500">No AI-inferred risk explanation is available.</p>
        )}
      </DisciplineBlock>

      <DisciplineBlock
        icon={<ShieldCheck size={15} className="text-emerald-600" aria-hidden="true" />}
        titleClass="text-emerald-800"
        title={text.authority_verified_findings}
        badge="Only authority officers can verify"
      >
        {Array.isArray(verified) && verified.length > 0 ? (
          <ul className="space-y-2">
            {verified.map((item, index) => (
              <li key={`verified-${index}`} className="rounded-lg border border-emerald-100 bg-emerald-50 p-3 text-sm text-emerald-900">
                {typeof item === 'string'
                  ? item
                  : Object.entries(item as Record<string, unknown>)
                      .filter(([, value]) => value != null && value !== '')
                      .map(([key, value]) => (
                        <span key={key} className="mr-2 inline-block">
                          <strong className="capitalize">{key.replaceAll('_', ' ')}:</strong>{' '}
                          {typeof value === 'object' ? JSON.stringify(value) : String(value)}
                        </span>
                      ))}
              </li>
            ))}
          </ul>
        ) : (
          <p className="flex items-start gap-2 text-slate-600">
            <ClipboardList size={15} className="mt-0.5 shrink-0 text-slate-400" aria-hidden="true" />
            No authority-verified findings recorded yet. This discovery is preliminary and requires
            authority review and inspection.
          </p>
        )}
      </DisciplineBlock>

      <p className="flex items-start gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
        <CheckCircle2 size={14} className="mt-0.5 shrink-0 text-slate-400" aria-hidden="true" />
        <span>{summary?.disclaimer || text.disclaimer}</span>
      </p>
    </div>
  )
}

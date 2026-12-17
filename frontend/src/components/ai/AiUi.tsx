import type { ReactNode } from 'react'
import { AlertTriangle, Bot, ShieldCheck, UserRound } from 'lucide-react'
import type { AiImageSeverity, AiLabels, AiRiskLevel, AiStatus } from '../../types/ai'
import { DEFAULT_AI_LABELS, formatPercent } from '../../utils/ai'

const STATUS_STYLES: Record<AiStatus, string> = {
  pending: 'border-slate-200 bg-slate-100 text-slate-700',
  processing: 'border-blue-200 bg-blue-50 text-blue-700',
  completed: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  failed: 'border-red-200 bg-red-50 text-red-700',
}

const STATUS_DOT: Record<AiStatus, string> = {
  pending: 'bg-slate-400',
  processing: 'animate-pulse bg-blue-500',
  completed: 'bg-emerald-500',
  failed: 'bg-red-500',
}

const STATUS_LABELS: Record<AiStatus, string> = {
  pending: 'Queued',
  processing: 'Processing',
  completed: 'Completed',
  failed: 'Failed',
}

export function AiStatusBadge({ status }: { status: AiStatus }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${STATUS_STYLES[status] ?? STATUS_STYLES.pending}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${STATUS_DOT[status] ?? STATUS_DOT.pending}`} />
      {STATUS_LABELS[status] ?? status}
    </span>
  )
}

const RISK_STYLES: Record<AiRiskLevel, string> = {
  low: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  medium: 'border-amber-200 bg-amber-50 text-amber-800',
  high: 'border-orange-200 bg-orange-50 text-orange-800',
  critical: 'border-red-200 bg-red-50 text-red-700',
}

const RISK_LABELS: Record<AiRiskLevel, string> = {
  low: 'Low risk',
  medium: 'Medium risk',
  high: 'High risk',
  critical: 'Critical risk',
}

export function RiskLevelBadge({
  level,
  showPreliminary = true,
}: {
  level: AiRiskLevel | null | undefined
  showPreliminary?: boolean
}) {
  if (!level) {
    return <span className="text-xs text-slate-500">Not assessed</span>
  }
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-semibold ${RISK_STYLES[level] ?? RISK_STYLES.low}`}
    >
      {RISK_LABELS[level] ?? level}
      {showPreliminary && <span className="font-normal opacity-80">· preliminary</span>}
    </span>
  )
}

const SEVERITY_STYLES: Record<AiImageSeverity, string> = {
  low: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  medium: 'border-amber-200 bg-amber-50 text-amber-800',
  high: 'border-orange-200 bg-orange-50 text-orange-800',
  critical: 'border-red-200 bg-red-50 text-red-700',
  unknown: 'border-slate-200 bg-slate-100 text-slate-600',
}

export function SeverityBadge({ severity }: { severity: AiImageSeverity | null | undefined }) {
  const key: AiImageSeverity = severity ?? 'unknown'
  return (
    <span className={`inline-flex rounded-full border px-2 py-0.5 text-xs font-medium capitalize ${SEVERITY_STYLES[key] ?? SEVERITY_STYLES.unknown}`}>
      {key === 'unknown' ? 'Severity unknown' : `${key} severity`}
    </span>
  )
}

export function ConfidenceBar({
  value,
  label = 'AI confidence',
}: {
  value: number | null | undefined
  label?: string
}) {
  const pct = Math.round(Math.max(0, Math.min(1, value ?? 0)) * 100)
  return (
    <div>
      <div className="flex items-center justify-between text-xs text-slate-500">
        <span>{label}</span>
        <span className="font-semibold text-slate-700">{formatPercent(value)}</span>
      </div>
      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100" aria-hidden="true">
        <div className="h-full rounded-full bg-violet-500" style={{ width: `${pct}%` }} />
      </div>
    </div>
  )
}

/**
 * Legend that keeps the three information sources visually distinct:
 * citizen-submitted, AI-generated preliminary, and authority verification.
 */
export function AiSourceLegend({ labels, className = '' }: { labels?: AiLabels | null; className?: string }) {
  const resolved = { ...DEFAULT_AI_LABELS, ...(labels ?? {}) }
  return (
    <ul className={`flex flex-wrap gap-2 text-xs ${className}`}>
      <li className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 font-medium text-slate-700">
        <UserRound size={13} aria-hidden="true" /> {resolved.citizen_submitted}
      </li>
      <li className="inline-flex items-center gap-1.5 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 font-medium text-violet-800">
        <Bot size={13} aria-hidden="true" /> {resolved.ai_findings}
      </li>
      <li className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 font-medium text-amber-800">
        <ShieldCheck size={13} aria-hidden="true" /> {resolved.verification}
      </li>
    </ul>
  )
}

export function AiBadge({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs font-semibold text-violet-800">
      <Bot size={13} aria-hidden="true" /> {children}
    </span>
  )
}

export function PreliminaryTag() {
  return (
    <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800">
      Preliminary · not authority-verified
    </span>
  )
}

export function AiDisclaimer({ text, className = '' }: { text?: string | null; className?: string }) {
  return (
    <p className={`flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900 ${className}`}>
      <AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
      <span>
        {text || DEFAULT_AI_LABELS.risk_disclaimer} AI outputs are preliminary and require authority
        review; they never officially verify a complaint.
      </span>
    </p>
  )
}

export function ChipList({
  items,
  tone = 'slate',
  empty = 'None',
}: {
  items: string[] | null | undefined
  tone?: 'slate' | 'violet' | 'amber'
  empty?: string
}) {
  const list = (items ?? []).filter(Boolean)
  if (list.length === 0) return <span className="text-xs text-slate-400">{empty}</span>
  const toneClass = {
    slate: 'border-slate-200 bg-slate-50 text-slate-700',
    violet: 'border-violet-200 bg-violet-50 text-violet-800',
    amber: 'border-amber-200 bg-amber-50 text-amber-800',
  }[tone]
  return (
    <div className="flex flex-wrap gap-1.5">
      {list.map((item, index) => (
        <span key={`${item}-${index}`} className={`rounded-full border px-2 py-0.5 text-xs ${toneClass}`}>
          {item}
        </span>
      ))}
    </div>
  )
}

export function InfoRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4">
      <dt className="shrink-0 text-xs text-slate-500">{label}</dt>
      <dd className="min-w-0 text-right text-sm font-medium text-slate-800">{children}</dd>
    </div>
  )
}

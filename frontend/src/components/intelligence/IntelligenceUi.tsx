import type { LucideIcon } from 'lucide-react'
import { AlertTriangle, RotateCcw, Search } from 'lucide-react'
import type {
  IntelligenceFilterValues,
  IntelligenceLabels,
  RecommendationStatus,
} from '../../types/intelligence'

export const RISK_CATEGORIES = [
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

export const COMPLAINT_CATEGORIES = [
  'Potholes and damaged roads',
  'Poor street lighting',
  'Missing or damaged road signs',
  'Faded road markings',
  'Unsafe pedestrian crossings',
  'Blocked footpaths',
  'Poor road visibility',
  'Waterlogging and drainage issues',
  'Dangerous road conditions',
  'Other',
]

export const SEVERITY_OPTIONS = [
  { value: '', label: 'All severities' },
  { value: 'low', label: 'Low' },
  { value: 'medium', label: 'Medium' },
  { value: 'high', label: 'High' },
  { value: 'critical', label: 'Critical' },
]

export const INVESTIGATION_STATUS_OPTIONS = [
  { value: '', label: 'All investigation statuses' },
  { value: 'pending_review', label: 'Pending Review' },
  { value: 'approved', label: 'Approved' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'awaiting_evidence', label: 'Awaiting Evidence' },
  { value: 'completed', label: 'Completed' },
  { value: 'rejected', label: 'Rejected' },
]

export const RECOMMENDATION_STATUS_OPTIONS = [
  { value: '', label: 'All recommendation statuses' },
  { value: 'pending_review', label: 'Pending Review' },
  { value: 'approved', label: 'Approved' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'completed', label: 'Completed' },
  { value: 'rejected', label: 'Rejected' },
]

export const EMPTY_FILTERS: IntelligenceFilterValues = {
  start_date: '',
  end_date: '',
  location: '',
  category: '',
  severity: '',
  investigation_status: '',
}

export function hasActiveFilters(filters: IntelligenceFilterValues): boolean {
  return Object.values(filters).some((value) => value.trim() !== '')
}

export function activeFilterCount(filters: IntelligenceFilterValues): number {
  return Object.values(filters).filter((value) => value.trim() !== '').length
}

const RECOMMENDATION_STATUS_STYLES: Record<RecommendationStatus, string> = {
  pending_review: 'border-amber-200 bg-amber-50 text-amber-800',
  approved: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  rejected: 'border-red-200 bg-red-50 text-red-700',
  in_progress: 'border-blue-200 bg-blue-50 text-blue-700',
  completed: 'border-teal-200 bg-teal-50 text-teal-800',
}

export const RECOMMENDATION_STATUS_LABELS: Record<RecommendationStatus, string> = {
  pending_review: 'Pending review',
  approved: 'Approved',
  rejected: 'Rejected',
  in_progress: 'In progress',
  completed: 'Completed',
}

export function RecommendationStatusBadge({
  status,
}: {
  status: RecommendationStatus | string | null | undefined
}) {
  const key = (status ?? 'pending_review') as RecommendationStatus
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-1 text-xs font-semibold ${
        RECOMMENDATION_STATUS_STYLES[key] ?? RECOMMENDATION_STATUS_STYLES.pending_review
      }`}
    >
      {RECOMMENDATION_STATUS_LABELS[key] ?? key}
    </span>
  )
}

export const MARKER_TYPE_LABELS: Record<string, string> = {
  risk_discovery: 'Risk discovery',
  complaint: 'Complaint location',
  investigation: 'Investigation',
  hotspot: 'Preliminary hotspot',
  evidence_needed: 'Evidence needed',
}

export function HotspotDisclaimer({
  text,
  className = '',
}: {
  text?: string | null
  className?: string
}) {
  return (
    <p
      className={`flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900 ${className}`}
    >
      <AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
      <span>
        {text ||
          'Preliminary analytical finding, not an officially confirmed dangerous zone. An on-site authority assessment is required.'}
      </span>
    </p>
  )
}

export function RecommendationDisclaimer({
  labels,
  className = '',
}: {
  labels?: IntelligenceLabels | null
  className?: string
}) {
  return (
    <p
      className={`flex items-start gap-2 rounded-xl border border-violet-200 bg-violet-50 p-3 text-xs leading-5 text-violet-900 ${className}`}
    >
      <AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
      <span>
        {labels?.recommendation_disclaimer ||
          labels?.disclaimer ||
          'AI-generated recommendation for authority review. It is not an approved government decision, does not guarantee accident prevention, and must be assessed by qualified authority officers.'}
      </span>
    </p>
  )
}

export function StatCard({
  label,
  value,
  icon: Icon,
  hint,
  tone = 'blue',
}: {
  label: string
  value: number | string
  icon: LucideIcon
  hint?: string
  tone?: 'blue' | 'emerald' | 'amber' | 'orange' | 'red' | 'violet' | 'slate' | 'teal'
}) {
  const toneClass: Record<string, string> = {
    blue: 'text-blue-600',
    emerald: 'text-emerald-600',
    amber: 'text-amber-600',
    orange: 'text-orange-600',
    red: 'text-red-600',
    violet: 'text-violet-600',
    slate: 'text-slate-600',
    teal: 'text-teal-600',
  }
  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm text-slate-500">{label}</p>
        <Icon className={toneClass[tone] ?? toneClass.blue} size={20} aria-hidden="true" />
      </div>
      <p className="mt-2 text-2xl font-bold text-slate-950 sm:text-3xl">{value}</p>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </article>
  )
}

export function IntelligenceFilterBar({
  values,
  onChange,
  onApply,
  onReset,
  showInvestigationStatus = true,
  applyLabel = 'Apply filters',
  loading = false,
}: {
  values: IntelligenceFilterValues
  onChange: (next: IntelligenceFilterValues) => void
  onApply: () => void
  onReset: () => void
  showInvestigationStatus?: boolean
  applyLabel?: string
  loading?: boolean
}) {
  const count = activeFilterCount(values)
  return (
    <form
      className="rounded-2xl border border-slate-200 bg-white p-4"
      onSubmit={(event) => {
        event.preventDefault()
        onApply()
      }}
      aria-label="Intelligence filters"
    >
      <div
        className={`grid gap-3 sm:grid-cols-2 lg:grid-cols-3 ${
          showInvestigationStatus ? 'xl:grid-cols-6' : 'xl:grid-cols-5'
        }`}
      >
        <label className="block text-xs font-medium text-slate-600">
          Start date
          <input
            type="date"
            value={values.start_date}
            onChange={(event) => onChange({ ...values, start_date: event.target.value })}
            className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
          />
        </label>
        <label className="block text-xs font-medium text-slate-600">
          End date
          <input
            type="date"
            value={values.end_date}
            onChange={(event) => onChange({ ...values, end_date: event.target.value })}
            className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
          />
        </label>
        <label className="block text-xs font-medium text-slate-600">
          Location search
          <span className="relative mt-1 block">
            <Search
              size={15}
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
              aria-hidden="true"
            />
            <input
              type="search"
              value={values.location}
              onChange={(event) => onChange({ ...values, location: event.target.value })}
              placeholder="Road, area or title"
              className="w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 text-sm text-slate-800"
            />
          </span>
        </label>
        <label className="block text-xs font-medium text-slate-600">
          Category
          <select
            value={values.category}
            onChange={(event) => onChange({ ...values, category: event.target.value })}
            className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
          >
            <option value="">All categories</option>
            <optgroup label="Risk categories">
              {RISK_CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {category}
                </option>
              ))}
            </optgroup>
            <optgroup label="Complaint categories">
              {COMPLAINT_CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {category}
                </option>
              ))}
            </optgroup>
          </select>
        </label>
        <label className="block text-xs font-medium text-slate-600">
          Severity / priority
          <select
            value={values.severity}
            onChange={(event) => onChange({ ...values, severity: event.target.value })}
            className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
          >
            {SEVERITY_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        {showInvestigationStatus && (
          <label className="block text-xs font-medium text-slate-600">
            Investigation status
            <select
              value={values.investigation_status}
              onChange={(event) =>
                onChange({ ...values, investigation_status: event.target.value })
              }
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
            >
              {INVESTIGATION_STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <button
          type="submit"
          disabled={loading}
          className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
        >
          {loading ? 'Loading...' : applyLabel}
        </button>
        <button
          type="button"
          onClick={onReset}
          disabled={loading && count === 0}
          className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 px-4 text-sm font-medium text-slate-600 hover:bg-slate-50"
        >
          <RotateCcw size={15} aria-hidden="true" /> Reset
        </button>
        {count > 0 && (
          <span className="text-xs text-slate-500">
            {count} active filter{count === 1 ? '' : 's'}
          </span>
        )}
      </div>
    </form>
  )
}

const ACTION_LABELS: Record<string, string> = {
  investigation_created: 'Investigation proposed',
  investigation_approved: 'Investigation approved',
  investigation_rejected: 'Investigation rejected',
  investigation_assigned: 'Investigation assigned',
  investigation_started: 'Investigation started',
  investigation_status_changed: 'Investigation status updated',
  investigation_completed: 'Investigation completed',
  investigation_conclusion_recorded: 'Conclusion recorded',
  evidence_request_created: 'Evidence request published',
  evidence_request_cancelled: 'Evidence request cancelled',
  evidence_submission_reviewed: 'Evidence submission reviewed',
  recommendation_approved: 'Recommendation approved',
  recommendation_rejected: 'Recommendation rejected',
  recommendation_in_progress: 'Recommendation moved to in progress',
  recommendation_completed: 'Recommendation completed',
  recommendation_edited: 'Recommendation edited',
  recommendation_pending_review: 'Recommendation pending review',
}

export function activityActionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action.replaceAll('_', ' ')
}

export function formatShortDate(value: string | null | undefined): string {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '-'
  return date.toLocaleDateString()
}

export function formatLatLng(
  latitude: number | null | undefined,
  longitude: number | null | undefined,
): string {
  if (
    latitude == null ||
    longitude == null ||
    !Number.isFinite(latitude) ||
    !Number.isFinite(longitude)
  ) {
    return 'Coordinates unavailable'
  }
  return `${latitude.toFixed(5)}, ${longitude.toFixed(5)}`
}

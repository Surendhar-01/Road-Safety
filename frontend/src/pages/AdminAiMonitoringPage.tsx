import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  Bot,
  CheckCircle2,
  Clock,
  Cpu,
  Layers,
  RefreshCw,
  ShieldAlert,
  XCircle,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../services/api'
import { getAdminAiSummary, getAiJobs, triggerComplaintAiAnalysis } from '../services/ai'
import type { AiAdminJob, AiAdminSummary, AiJobsResponse, AiStatus } from '../types/ai'
import type { LucideIcon } from 'lucide-react'
import { ErrorState } from '../components/ErrorState'
import { AiSourceLegend, AiStatusBadge, RiskLevelBadge } from '../components/ai/AiUi'
import { DEFAULT_AI_LABELS, formatDateTime } from '../utils/ai'

type StatusFilter = 'all' | AiStatus

const STATUS_FILTERS: Array<{ key: StatusFilter; label: string }> = [
  { key: 'all', label: 'All' },
  { key: 'pending', label: 'Pending' },
  { key: 'processing', label: 'Processing' },
  { key: 'completed', label: 'Completed' },
  { key: 'failed', label: 'Failed' },
]

function ConfigStatus({ ok, okLabel, badLabel }: { ok: boolean; okLabel: string; badLabel: string }) {
  return (
    <span
      className={`inline-flex rounded-full border px-2 py-0.5 text-xs font-semibold ${
        ok
          ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
          : 'border-amber-200 bg-amber-50 text-amber-800'
      }`}
    >
      {ok ? okLabel : badLabel}
    </span>
  )
}

export function AdminAiMonitoringPage() {
  const { session } = useAuth()
  const token = session?.access_token
  const [summary, setSummary] = useState<AiAdminSummary | null>(null)
  const [jobs, setJobs] = useState<AiJobsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [jobsError, setJobsError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [retryingId, setRetryingId] = useState<string | null>(null)
  const [notice, setNotice] = useState('')
  const [actionError, setActionError] = useState('')

  useEffect(() => {
    if (!token) return
    let cancelled = false
    getAdminAiSummary(token)
      .then((result) => {
        if (cancelled) return
        setSummary(result)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load AI monitoring summary.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, refreshKey])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    getAiJobs(token, {
      limit: 100,
      ...(statusFilter === 'all' ? {} : { status: statusFilter }),
    })
      .then((result) => {
        if (cancelled) return
        setJobs(result)
        setJobsError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setJobsError(getErrorMessage(requestError, 'Could not load AI processing jobs.'))
      })
    return () => {
      cancelled = true
    }
  }, [token, refreshKey, statusFilter])

  const activeJobs = summary ? summary.jobs.pending + summary.jobs.processing : 0
  useEffect(() => {
    if (activeJobs <= 0) return
    const timer = window.setTimeout(() => setRefreshKey((key) => key + 1), 4000)
    return () => window.clearTimeout(timer)
  }, [activeJobs, refreshKey])

  const handleRetry = async (job: AiAdminJob) => {
    if (!token || retryingId) return
    setRetryingId(job.complaint_id)
    setActionError('')
    setNotice('')
    try {
      const result = await triggerComplaintAiAnalysis(token, job.complaint_id)
      const title = job.complaint?.title || `complaint ${job.complaint_id.slice(0, 8)}…`
      setNotice(`Retry requested for “${title}”. ${result.message}`)
      await new Promise((resolve) => window.setTimeout(resolve, 1200))
      setRefreshKey((key) => key + 1)
    } catch (requestError: unknown) {
      setActionError(getErrorMessage(requestError, 'Could not schedule the AI retry.'))
    } finally {
      setRetryingId(null)
    }
  }

  const modelItems = summary
    ? [
        {
          label: 'Text understanding',
          provider: summary.models.text.provider,
          model: summary.models.text.model,
          ok: summary.models.text.configured,
          okLabel: 'Configured',
          badLabel: 'Not configured',
        },
        {
          label: 'Image analysis',
          provider: summary.models.image.provider,
          model: summary.models.image.model,
          ok: summary.models.image.configured,
          okLabel: 'Configured',
          badLabel: 'Not configured',
        },
        {
          label: 'Semantic embeddings',
          provider: summary.models.embedding.provider,
          model: summary.models.embedding.model,
          ok: summary.models.embedding.installed,
          okLabel: 'Installed',
          badLabel: 'Not installed',
        },
      ]
    : []

  const jobItems = jobs?.jobs ?? []
  const jobStatCards: Array<{ label: string; value: number; Icon: LucideIcon; iconClass: string }> = summary
    ? [
        { label: 'Total jobs', value: summary.jobs.total, Icon: Bot, iconClass: 'text-violet-600' },
        { label: 'Completed (success)', value: summary.jobs.completed, Icon: CheckCircle2, iconClass: 'text-emerald-600' },
        { label: 'Failed', value: summary.jobs.failed, Icon: XCircle, iconClass: 'text-red-600' },
        { label: 'Pending', value: summary.jobs.pending, Icon: Clock, iconClass: 'text-slate-500' },
        { label: 'Processing', value: summary.jobs.processing, Icon: RefreshCw, iconClass: 'text-blue-600' },
        { label: 'Retried jobs (attempts > 1)', value: summary.jobs.retried_jobs, Icon: RefreshCw, iconClass: 'text-amber-600' },
        { label: 'Total processing attempts', value: summary.jobs.total_attempts, Icon: Activity, iconClass: 'text-slate-500' },
        { label: 'Pending + processing', value: summary.jobs.pending + summary.jobs.processing, Icon: Clock, iconClass: 'text-blue-600' },
      ]
    : []

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">Admin</p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <Activity size={24} className="text-violet-600" aria-hidden="true" /> AI monitoring
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Background AI processing jobs, successes and failures, retry status, grouping statistics
            and model configuration status. Secrets are never displayed.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setRefreshKey((key) => key + 1)}
          className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh
        </button>
      </div>

      <AiSourceLegend labels={DEFAULT_AI_LABELS} />

      {error && <ErrorState message={error} />}
      {actionError && <ErrorState message={actionError} />}
      {notice && (
        <p className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800" role="status">
          {notice}
        </p>
      )}

      {loading && !summary ? (
        <p className="text-sm text-slate-500" role="status">Loading AI monitoring data...</p>
      ) : null}

      {summary && (
        <>
          {/* Model configuration status */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Model configuration status">
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <Cpu size={18} className="text-violet-600" aria-hidden="true" /> Model configuration status
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Only configuration status is shown; API keys and secrets are never exposed.
            </p>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {modelItems.map((item) => (
                <div key={item.label} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="text-xs text-slate-500">{item.label}</p>
                      <p className="mt-1 font-semibold text-slate-900">{item.model}</p>
                      <p className="text-xs text-slate-500">{item.provider}</p>
                    </div>
                    <ConfigStatus ok={item.ok} okLabel={item.okLabel} badLabel={item.badLabel} />
                  </div>
                </div>
              ))}
            </div>
            <dl className="mt-3 grid gap-2 text-xs text-slate-600 sm:grid-cols-3">
              <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2">
                <dt>Similarity threshold</dt>
                <dd className="font-semibold text-slate-800">{summary.models.similarity_threshold}</dd>
              </div>
              <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2">
                <dt>Location radius</dt>
                <dd className="font-semibold text-slate-800">{summary.models.location_radius_meters} m</dd>
              </div>
              <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2">
                <dt>Database service role</dt>
                <dd>
                  <ConfigStatus
                    ok={summary.models.service_role_configured}
                    okLabel="Configured"
                    badLabel="Not configured"
                  />
                </dd>
              </div>
            </dl>
          </section>

          {/* Job statistics */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Job statistics">
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <Bot size={18} className="text-violet-600" aria-hidden="true" /> AI processing jobs
            </h2>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {jobStatCards.map(({ label, value, Icon, iconClass }) => (
                <article key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs text-slate-500">{label}</p>
                    <Icon size={16} className={iconClass} aria-hidden="true" />
                  </div>
                  <p className="mt-1 text-2xl font-bold text-slate-950">{value}</p>
                </article>
              ))}
            </div>
            {Object.keys(summary.jobs.failure_codes).length > 0 && (
              <div className="mt-3">
                <p className="text-xs font-semibold text-slate-600">Failure breakdown by reason code</p>
                <div className="mt-1 flex flex-wrap gap-2">
                  {Object.entries(summary.jobs.failure_codes).map(([code, count]) => (
                    <span
                      key={code}
                      className="rounded-full border border-red-200 bg-red-50 px-2.5 py-1 text-xs text-red-700"
                    >
                      <span className="font-mono">{code}</span> · {count}
                    </span>
                  ))}
                </div>
              </div>
            )}
            <p className="mt-3 text-xs text-slate-500">
              Success rate:{' '}
              <strong className="text-slate-700">
                {summary.jobs.total > 0
                  ? `${Math.round((summary.jobs.completed / summary.jobs.total) * 100)}%`
                  : '—'}
              </strong>{' '}
              · Background jobs auto-refresh while pending or processing work exists.
            </p>
          </section>

          {/* Analyses, groups, risk */}
          <div className="grid gap-4 lg:grid-cols-3">
            <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Analysis statistics">
              <h3 className="text-sm font-bold text-slate-900">AI analyses</h3>
              <dl className="mt-2 space-y-1.5 text-sm">
                {[
                  ['Total stored analyses', summary.analyses.total],
                  ['Successful', summary.analyses.successful],
                  ['Failed', summary.analyses.failed],
                  ['Pending', summary.analyses.pending],
                  ['Processing', summary.analyses.processing],
                  ['Flagged for human review', summary.analyses.human_review_required],
                ].map(([label, value]) => (
                  <div key={String(label)} className="flex items-center justify-between gap-2 border-b border-slate-100 pb-1 last:border-0">
                    <dt className="text-slate-500">{label}</dt>
                    <dd className="font-semibold text-slate-900">{value}</dd>
                  </div>
                ))}
              </dl>
            </section>
            <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Grouping statistics">
              <h3 className="flex items-center gap-1.5 text-sm font-bold text-slate-900">
                <Layers size={15} className="text-violet-600" aria-hidden="true" /> Complaint grouping
              </h3>
              <dl className="mt-2 space-y-1.5 text-sm">
                {[
                  ['Total groups', summary.groups.total_groups],
                  ['AI-generated groups', summary.groups.ai_generated_groups],
                  ['Total memberships', summary.groups.total_memberships],
                  ['Groups with 2+ reports', summary.groups.multi_member_groups],
                  ['Average reports per group', summary.groups.average_members_per_group],
                ].map(([label, value]) => (
                  <div key={String(label)} className="flex items-center justify-between gap-2 border-b border-slate-100 pb-1 last:border-0">
                    <dt className="text-slate-500">{label}</dt>
                    <dd className="font-semibold text-slate-900">{value}</dd>
                  </div>
                ))}
              </dl>
            </section>
            <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="Risk assessment statistics">
              <h3 className="flex items-center gap-1.5 text-sm font-bold text-slate-900">
                <ShieldAlert size={15} className="text-violet-600" aria-hidden="true" /> Preliminary risk
                assessments
              </h3>
              <p className="mt-2 text-3xl font-bold text-slate-950">{summary.risk_assessments.total}</p>
              <p className="text-xs text-slate-500">stored AI preliminary assessments</p>
              <div className="mt-2 flex flex-wrap gap-2">
                {(['low', 'medium', 'high', 'critical'] as const).map((level) => (
                  <div key={level} className="flex items-center gap-1.5">
                    <RiskLevelBadge level={level} showPreliminary={false} />
                    <span className="text-xs font-semibold text-slate-700">
                      {summary.risk_assessments.by_level[level]}
                    </span>
                  </div>
                ))}
              </div>
              <p className="mt-2 text-xs text-slate-500">
                Human review required: {summary.risk_assessments.human_review_required} ·{' '}
                {summary.risk_assessments.preliminary_only
                  ? 'All stored assessments are preliminary (never auto-verified).'
                  : 'Some stored assessments are not marked preliminary — review data.'}
              </p>
            </section>
          </div>
        </>
      )}

      {/* Jobs list */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5" aria-label="AI processing jobs list">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-slate-950">Processing jobs</h2>
            <p className="mt-1 text-xs text-slate-500">
              Retry failed jobs to re-run the full AI pipeline safely. Retries do not create duplicate
              groups or risk assessments.
            </p>
          </div>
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
        </div>

        {jobsError && <div className="mt-3"><ErrorState message={jobsError} /></div>}

        {!jobs && !jobsError ? (
          <p className="mt-4 text-sm text-slate-500" role="status">Loading jobs...</p>
        ) : jobItems.length === 0 ? (
          <div className="mt-4 rounded-xl border border-dashed border-slate-300 bg-slate-50 px-5 py-8 text-center text-sm text-slate-500">
            No AI processing jobs match this filter.
          </div>
        ) : (
          <>
            {/* Desktop table */}
            <div className="mt-4 hidden overflow-x-auto rounded-xl border border-slate-200 md:block">
              <table className="min-w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Complaint</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Attempts</th>
                    <th className="px-4 py-3">Error</th>
                    <th className="px-4 py-3">Created</th>
                    <th className="px-4 py-3">Started</th>
                    <th className="px-4 py-3">Completed</th>
                    <th className="px-4 py-3">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {jobItems.map((job) => (
                    <tr key={job.id} className="border-b border-slate-100 align-top last:border-0">
                      <td className="px-4 py-3">
                        <Link
                          to={`/admin/reports/${job.complaint_id}`}
                          className="font-medium text-blue-700 hover:underline"
                        >
                          {job.complaint?.title || `Complaint ${job.complaint_id.slice(0, 8)}…`}
                        </Link>
                        <p className="mt-0.5 text-xs text-slate-500">
                          {job.complaint?.category || 'Uncategorised'} ·{' '}
                          {job.complaint?.severity || 'unknown'} severity
                          {job.complaint?.road_name ? ` · ${job.complaint.road_name}` : ''}
                        </p>
                      </td>
                      <td className="px-4 py-3"><AiStatusBadge status={job.status} /></td>
                      <td className="px-4 py-3 text-slate-700">
                        {job.attempts}
                        {job.attempts > 1 && <span className="ml-1 text-xs text-amber-700">(retried)</span>}
                      </td>
                      <td className="max-w-56 px-4 py-3 text-xs text-slate-600">
                        {job.error_code || job.error_message ? (
                          <>
                            {job.error_code && (
                              <span className="block font-mono text-red-700">{job.error_code}</span>
                            )}
                            {job.error_message && <span className="block">{job.error_message}</span>}
                          </>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                        {formatDateTime(job.created_at)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                        {formatDateTime(job.started_at)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
                        {formatDateTime(job.completed_at)}
                      </td>
                      <td className="px-4 py-3">
                        {job.status === 'failed' ? (
                          <button
                            type="button"
                            onClick={() => void handleRetry(job)}
                            disabled={retryingId === job.complaint_id}
                            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-violet-600 px-3 text-xs font-semibold text-white hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-60"
                          >
                            <RefreshCw
                              size={13}
                              className={retryingId === job.complaint_id ? 'animate-spin' : ''}
                              aria-hidden="true"
                            />
                            {retryingId === job.complaint_id ? 'Scheduling...' : 'Retry'}
                          </button>
                        ) : job.status === 'pending' || job.status === 'processing' ? (
                          <span className="text-xs text-blue-700">In queue</span>
                        ) : (
                          <span className="text-xs text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile cards */}
            <div className="mt-4 space-y-3 md:hidden">
              {jobItems.map((job) => (
                <article key={job.id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <Link
                      to={`/admin/reports/${job.complaint_id}`}
                      className="min-w-0 font-semibold text-blue-700 hover:underline"
                    >
                      {job.complaint?.title || `Complaint ${job.complaint_id.slice(0, 8)}…`}
                    </Link>
                    <AiStatusBadge status={job.status} />
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    {job.complaint?.category || 'Uncategorised'} · {job.complaint?.severity || 'unknown'}{' '}
                    severity
                    {job.complaint?.road_name ? ` · ${job.complaint.road_name}` : ''}
                  </p>
                  <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
                    <div>
                      <dt className="text-slate-500">Attempts</dt>
                      <dd className="font-medium text-slate-800">
                        {job.attempts}
                        {job.attempts > 1 ? ' (retried)' : ''}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Created</dt>
                      <dd className="font-medium text-slate-800">{formatDateTime(job.created_at)}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Started</dt>
                      <dd className="font-medium text-slate-800">{formatDateTime(job.started_at)}</dd>
                    </div>
                    <div>
                      <dt className="text-slate-500">Completed</dt>
                      <dd className="font-medium text-slate-800">{formatDateTime(job.completed_at)}</dd>
                    </div>
                  </dl>
                  {(job.error_code || job.error_message) && (
                    <p className="mt-2 rounded-lg border border-red-200 bg-red-50 p-2 text-xs text-red-700">
                      {job.error_code && <span className="block font-mono">{job.error_code}</span>}
                      {job.error_message}
                    </p>
                  )}
                  {job.status === 'failed' && (
                    <button
                      type="button"
                      onClick={() => void handleRetry(job)}
                      disabled={retryingId === job.complaint_id}
                      className="mt-3 inline-flex min-h-10 items-center gap-2 rounded-xl bg-violet-600 px-3 text-sm font-semibold text-white hover:bg-violet-700 disabled:cursor-not-allowed disabled:opacity-60"
                    >
                      <RefreshCw
                        size={14}
                        className={retryingId === job.complaint_id ? 'animate-spin' : ''}
                        aria-hidden="true"
                      />
                      {retryingId === job.complaint_id ? 'Scheduling...' : 'Retry AI analysis'}
                    </button>
                  )}
                </article>
              ))}
            </div>
          </>
        )}
      </section>
    </div>
  )
}

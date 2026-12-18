import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  ArrowUpRight,
  BarChart3,
  Bot,
  Camera,
  CheckCircle2,
  ClipboardCheck,
  Cpu,
  Database,
  FileText,
  Map,
  MapPin,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  Users,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../services/api'
import { getAdminDashboard } from '../services/intelligence'
import type { AdminDashboardResponse } from '../types/intelligence'
import { Loading } from '../components/Loading'
import { ErrorState } from '../components/ErrorState'
import { EmptyState } from '../components/EmptyState'
import { RiskLevelBadge } from '../components/ai/AiUi'
import {
  DiscoveryStatusBadge,
  InvestigationStatusBadge,
} from '../components/risks/RiskUi'
import {
  HotspotDisclaimer,
  RecommendationDisclaimer,
  StatCard,
  activityActionLabel,
} from '../components/intelligence/IntelligenceUi'
import { formatDateTime } from '../utils/ai'

function ConfigStatus({
  ok,
  okLabel,
  badLabel,
}: {
  ok: boolean
  okLabel: string
  badLabel: string
}) {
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

function BreakdownChips({ data }: { data: Array<{ name: string; value: number; label?: string }> }) {
  if (!data || data.length === 0) {
    return <p className="text-xs text-slate-500">No breakdown data available.</p>
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {data.map((item) => (
        <span
          key={item.name}
          className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700"
        >
          {item.label ?? item.name.replaceAll('_', ' ')}
          <strong className="text-slate-900">{item.value}</strong>
        </span>
      ))}
    </div>
  )
}

export function AdminDashboard() {
  const { profile, session } = useAuth()
  const token = session?.access_token
  const [data, setData] = useState<AdminDashboardResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    getAdminDashboard(token)
      .then((result) => {
        if (cancelled) return
        setData(result)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load the admin dashboard.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, refreshKey])

  if (loading && !data) return <Loading label="Loading admin dashboard..." />

  const stats = data?.stats

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="flex flex-wrap items-center gap-2 text-sm text-slate-500">
            Admin dashboard
            <span className="rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-800">
              Read-only oversight
            </span>
          </p>
          <h1 className="mt-1 text-2xl font-bold text-slate-950">
            Welcome, {profile?.full_name || 'Admin'}
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">
            System-wide monitoring of complaints, citizens, authorities, risk discoveries,
            investigations, AI recommendations, preliminary geographic hotspots, AI processing and
            system health. Admin accounts cannot change workflow, evidence or recommendation records.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setRefreshKey((value) => value + 1)}
          className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh
        </button>
      </div>

      {error && <ErrorState message={error} />}

      {data && stats && (
        <>
          <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Admin statistics">
            <StatCard label="Total complaints" value={stats.total_complaints} icon={FileText} tone="blue" />
            <StatCard label="Citizens" value={stats.total_citizens} icon={Users} tone="emerald" />
            <StatCard label="Authorities" value={stats.total_authorities} icon={ShieldCheck} tone="teal" />
            <StatCard label="Admins" value={stats.total_admins} icon={ShieldAlert} tone="slate" />
            <StatCard
              label="Risk discoveries"
              value={stats.total_risk_discoveries}
              icon={ShieldAlert}
              tone="orange"
            />
            <StatCard
              label="Preliminary hotspots"
              value={stats.geographic_hotspots}
              icon={MapPin}
              tone="amber"
              hint="Not officially confirmed dangerous zones"
            />
          </section>

          <nav className="flex flex-wrap gap-2" aria-label="Admin quick links">
            <Link
              to="/admin/map"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 px-3 text-sm font-semibold text-blue-800 hover:bg-blue-100"
            >
              <Map size={15} aria-hidden="true" /> Risk Map
            </Link>
            <Link
              to="/admin/analytics"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <BarChart3 size={15} aria-hidden="true" /> Analytics &amp; Reports
            </Link>
            <Link
              to="/admin/recommendations"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <ClipboardCheck size={15} aria-hidden="true" /> Recommendations
            </Link>
            <Link
              to="/admin/investigations"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Search size={15} aria-hidden="true" /> Investigation Monitoring
            </Link>
            <Link
              to="/admin/risk"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <ShieldAlert size={15} aria-hidden="true" /> Risk Discoveries
            </Link>
            <Link
              to="/admin/ai"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Activity size={15} aria-hidden="true" /> AI Monitoring
            </Link>
            <Link
              to="/admin/reports"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <FileText size={15} aria-hidden="true" /> Report Management
            </Link>
          </nav>

          <div className="grid gap-4 xl:grid-cols-2">
            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Search size={19} className="text-blue-600" aria-hidden="true" /> Investigation
                overview
              </h2>
              <div className="mt-3 grid gap-2 sm:grid-cols-3">
                {[
                  ['Total', data.investigations.total],
                  ['Pending review', data.investigations.pending_review],
                  ['Active', data.investigations.active],
                  ['Completed', data.investigations.completed],
                  ['Rejected', data.investigations.rejected],
                  ['Unresolved high priority', data.investigations.unresolved_high_priority_count],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">{label}</p>
                    <p className="mt-1 text-2xl font-bold text-slate-950">{value}</p>
                  </div>
                ))}
              </div>
              <div className="mt-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By status
                </p>
                <BreakdownChips data={data.investigations.by_status} />
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By priority
                </p>
                <BreakdownChips data={data.investigations.by_priority} />
              </div>
              {data.investigations.unresolved_high_priority.length > 0 && (
                <div className="mt-3">
                  <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                    Unresolved high-priority investigations
                  </p>
                  <ul className="mt-2 space-y-2">
                    {data.investigations.unresolved_high_priority.map((item) => (
                      <li key={item.id} className="rounded-xl border border-slate-200 p-3">
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <Link
                            to={`/admin/investigations?focus=${item.id}`}
                            className="min-w-0 text-sm font-semibold text-slate-900 hover:text-blue-700"
                          >
                            {item.title}
                          </Link>
                          <InvestigationStatusBadge status={item.investigation_status} />
                        </div>
                        <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                          <RiskLevelBadge level={item.priority} showPreliminary={false} />
                          <span>Updated {formatDateTime(item.updated_at)}</span>
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                  <ClipboardCheck size={19} className="text-violet-600" aria-hidden="true" /> AI
                  recommendations overview
                </h2>
                <Link
                  to="/admin/recommendations"
                  className="text-xs font-semibold text-blue-700 hover:underline"
                >
                  View read-only
                </Link>
              </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-3">
                {[
                  ['Total', data.recommendations.total],
                  ['Awaiting review', data.recommendations.awaiting_review],
                  ['Approved', data.recommendations.status_counts.approved ?? 0],
                  ['In progress', data.recommendations.status_counts.in_progress ?? 0],
                  ['Completed', data.recommendations.status_counts.completed ?? 0],
                  ['Rejected', data.recommendations.status_counts.rejected ?? 0],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">{label}</p>
                    <p className="mt-1 text-2xl font-bold text-slate-950">{value}</p>
                  </div>
                ))}
              </div>
              <div className="mt-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By status
                </p>
                <BreakdownChips data={data.recommendations.by_status} />
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By priority
                </p>
                <BreakdownChips data={data.recommendations.by_priority} />
              </div>
              <RecommendationDisclaimer labels={data.labels} className="mt-3" />
            </section>

            <section className="rounded-2xl border border-violet-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Bot size={19} className="text-violet-600" aria-hidden="true" /> AI processing
                overview
              </h2>
              <div className="mt-3 grid gap-2 sm:grid-cols-3">
                {[
                  ['AI jobs total', data.ai_processing.jobs_total],
                  ['Completed jobs', data.ai_processing.completed_jobs],
                  ['Pending jobs', data.ai_processing.pending_jobs],
                  ['Processing jobs', data.ai_processing.processing_jobs],
                  ['Failed jobs', data.ai_processing.failed_jobs],
                  ['Analyses total', data.ai_processing.analyses_total],
                  ['Needs human review', data.ai_processing.human_review_required],
                ].map(([label, value]) => (
                  <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                    <p className="text-xs text-slate-500">{label}</p>
                    <p className="mt-1 text-2xl font-bold text-slate-950">{value}</p>
                  </div>
                ))}
              </div>
              <div className="mt-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Jobs by status
                </p>
                <BreakdownChips
                  data={Object.entries(data.ai_processing.jobs_by_status).map(([name, value]) => ({
                    name,
                    value,
                  }))}
                />
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Analyses by status
                </p>
                <BreakdownChips
                  data={Object.entries(data.ai_processing.analyses_by_status).map(
                    ([name, value]) => ({ name, value }),
                  )}
                />
              </div>
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Users size={19} className="text-emerald-600" aria-hidden="true" /> User management
                overview
              </h2>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Pending authority approvals</p>
                  <p className="mt-1 text-2xl font-bold text-slate-950">
                    {data.user_management_overview.pending_authority_approvals}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Total users</p>
                  <p className="mt-1 text-2xl font-bold text-slate-950">
                    {data.system_health_overview.counts.profiles ?? 0}
                  </p>
                </div>
              </div>
              <div className="mt-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Users by role
                </p>
                <BreakdownChips data={data.user_management_overview.by_role} />
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Authorities by approval status
                </p>
                <BreakdownChips
                  data={Object.entries(data.user_management_overview.authorities_by_approval).map(
                    ([name, value]) => ({ name, value }),
                  )}
                />
              </div>
              <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
                Recently registered users
              </p>
              <ul className="mt-2 space-y-1.5">
                {(data.user_management_overview.recent_users ?? []).slice(0, 6).map((user) => (
                  <li
                    key={user.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs"
                  >
                    <span className="min-w-0 truncate font-semibold text-slate-800">
                      {user.full_name || 'Unnamed user'}
                    </span>
                    <span className="text-slate-500">
                      {user.role}
                      {user.authority_approval_status ? ` | ${user.authority_approval_status}` : ''}{' '}
                      | {formatDateTime(user.created_at)}
                    </span>
                  </li>
                ))}
              </ul>
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Activity size={19} className="text-blue-600" aria-hidden="true" /> Authority activity
                monitoring
              </h2>
              {data.authority_activity_monitoring.length === 0 ? (
                <div className="mt-3">
                  <EmptyState
                    icon={Activity}
                    title="No authority activity recorded"
                    description="Investigation workflow actions and recommendation reviews by authority officers appear here."
                  />
                </div>
              ) : (
                <ul className="mt-3 space-y-2">
                  {data.authority_activity_monitoring.slice(0, 8).map((item) => (
                    <li key={item.actor_id} className="rounded-xl border border-slate-200 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="text-sm font-semibold text-slate-900">
                            {item.actor_name || 'Unknown authority'}
                          </p>
                          <p className="text-xs text-slate-500">
                            {item.actor_role || 'authority'}
                            {item.actor_email ? ` | ${item.actor_email}` : ''}
                          </p>
                        </div>
                        <span className="rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-xs font-semibold text-blue-800">
                          {item.action_count} action{item.action_count === 1 ? '' : 's'}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-slate-600">
                        {item.investigation_action_count} investigation action
                        {item.investigation_action_count === 1 ? '' : 's'} |{' '}
                        {item.recommendation_review_count} recommendation review
                        {item.recommendation_review_count === 1 ? '' : 's'} | Last action{' '}
                        {formatDateTime(item.last_action_at)}
                      </p>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {Object.entries(item.actions).map(([action, count]) => (
                          <span
                            key={action}
                            className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-600"
                          >
                            {activityActionLabel(action)}: {count}
                          </span>
                        ))}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <ShieldAlert size={19} className="text-orange-600" aria-hidden="true" /> Risk discovery
                monitoring
              </h2>
              <div className="mt-3 grid gap-2 sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Total discoveries</p>
                  <p className="mt-1 text-2xl font-bold text-slate-950">
                    {data.risk_discovery_monitoring.total}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">High-risk discoveries</p>
                  <p className="mt-1 text-2xl font-bold text-slate-950">
                    {data.risk_discovery_monitoring.by_risk_level.find((item) => item.name === 'high')
                      ?.value ?? 0}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Critical-risk discoveries</p>
                  <p className="mt-1 text-2xl font-bold text-slate-950">
                    {data.risk_discovery_monitoring.by_risk_level.find(
                      (item) => item.name === 'critical',
                    )?.value ?? 0}
                  </p>
                </div>
              </div>
              <div className="mt-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By status
                </p>
                <BreakdownChips data={data.risk_discovery_monitoring.by_status} />
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By risk level
                </p>
                <BreakdownChips data={data.risk_discovery_monitoring.by_risk_level} />
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By category
                </p>
                <BreakdownChips data={data.risk_discovery_monitoring.by_category} />
              </div>
              <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
                Recent discoveries
              </p>
              {data.risk_discovery_monitoring.recent_discoveries.length === 0 ? (
                <p className="mt-2 text-sm text-slate-500">No risk discoveries recorded yet.</p>
              ) : (
                <ul className="mt-2 space-y-2">
                  {data.risk_discovery_monitoring.recent_discoveries.map((item) => (
                    <li key={item.id} className="rounded-xl border border-slate-200 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <Link
                          to={`/admin/risk?focus=${item.id}`}
                          className="min-w-0 text-sm font-semibold text-slate-900 hover:text-blue-700"
                        >
                          {item.title}
                        </Link>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {item.risk_level && (
                            <RiskLevelBadge level={item.risk_level} showPreliminary={false} />
                          )}
                          <DiscoveryStatusBadge status={item.discovery_status} />
                        </div>
                      </div>
                      <p className="mt-1 text-xs text-slate-500">
                        {item.risk_category || 'Uncategorised'} | score {item.risk_score ?? '-'}/100 |{' '}
                        {item.location_label || 'Location not recorded'} | Updated{' '}
                        {formatDateTime(item.updated_at)}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Search size={19} className="text-indigo-600" aria-hidden="true" /> Investigation
                monitoring activity
              </h2>
              <div className="mt-3 space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By status
                </p>
                <BreakdownChips data={data.investigation_monitoring.by_status} />
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  By priority
                </p>
                <BreakdownChips data={data.investigation_monitoring.by_priority} />
              </div>
              <p className="mt-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
                Recent investigation actions
              </p>
              {data.investigation_monitoring.recent_actions.length === 0 ? (
                <p className="mt-2 text-sm text-slate-500">No investigation actions recorded yet.</p>
              ) : (
                <ul className="mt-2 space-y-2">
                  {data.investigation_monitoring.recent_actions.map((action) => (
                    <li key={action.id} className="rounded-xl border border-slate-200 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <p className="text-sm font-semibold text-slate-900">
                          {activityActionLabel(action.action)}
                        </p>
                        {action.investigation_id && (
                          <Link
                            to={`/admin/investigations?focus=${action.investigation_id}`}
                            className="inline-flex items-center gap-1 text-xs font-semibold text-blue-700 hover:underline"
                          >
                            Open <ArrowUpRight size={12} aria-hidden="true" />
                          </Link>
                        )}
                      </div>
                      <p className="mt-1 text-xs text-slate-500">
                        {action.actor?.full_name || 'System'} | {formatDateTime(action.created_at)}
                      </p>
                      {action.reason && <p className="mt-1 text-xs text-slate-600">{action.reason}</p>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          <section className="rounded-2xl border border-amber-200 bg-white p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <MapPin size={19} className="text-amber-600" aria-hidden="true" /> Geographic hotspots
                (preliminary)
              </h2>
              <Link
                to="/admin/map"
                className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Open risk map
              </Link>
            </div>
            <HotspotDisclaimer text={data.geographic_hotspots.disclaimer} className="mt-3" />
            {data.geographic_hotspots.items.length === 0 ? (
              <div className="mt-3">
                <EmptyState
                  icon={MapPin}
                  title="No preliminary hotspots detected"
                  description="Hotspots require at least two compatible risk discoveries with real coordinates within the default cluster radius."
                />
              </div>
            ) : (
              <ul className="mt-3 grid gap-2 lg:grid-cols-2">
                {data.geographic_hotspots.items.map((item) => (
                  <li key={item.id} className="rounded-xl border border-amber-200 bg-amber-50/50 p-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-slate-900">{item.title}</p>
                        <p className="text-xs text-slate-500">
                          {item.geographic_area} ({item.latitude.toFixed(5)}, {item.longitude.toFixed(5)})
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <RiskLevelBadge level={item.preliminary_risk_level} showPreliminary={false} />
                        <span className="rounded-full border border-slate-200 bg-white px-2 py-0.5 text-xs font-semibold text-slate-700">
                          Score {item.preliminary_risk_score}/100
                        </span>
                      </div>
                    </div>
                    <p className="mt-1 text-xs text-slate-600">
                      {item.risk_discovery_count} related discoveries | {item.supporting_complaint_count}{' '}
                      supporting complaints | {item.dominant_categories.join(', ') || 'Uncategorised'}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <Database size={19} className="text-slate-600" aria-hidden="true" /> System health
              overview
            </h2>
            <div className="mt-3 grid gap-3 lg:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm font-semibold text-slate-800">Database</p>
                  <ConfigStatus
                    ok={data.system_health_overview.database === 'ok'}
                    okLabel="Operational"
                    badLabel="Unavailable"
                  />
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  Checked {formatDateTime(data.system_health_overview.checked_at)}
                </p>
                <div className="mt-2 grid grid-cols-3 gap-2">
                  {Object.entries(data.system_health_overview.counts).map(([table, count]) => (
                    <div key={table} className="rounded-lg border border-slate-200 bg-white p-2">
                      <p className="truncate text-[11px] text-slate-500">{table.replaceAll('_', ' ')}</p>
                      <p className="text-base font-bold text-slate-900">{count}</p>
                    </div>
                  ))}
                </div>
              </div>
              <div className="space-y-3">
                <div className="rounded-xl border border-slate-200 p-3">
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                    <Cpu size={15} className="text-violet-600" aria-hidden="true" /> AI services
                  </h3>
                  <ul className="mt-2 space-y-2 text-xs">
                    <li className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-slate-600">
                        Groq text model: {data.system_health_overview.ai_services.groq_model}
                      </span>
                      <ConfigStatus
                        ok={data.system_health_overview.ai_services.groq_text === 'configured'}
                        okLabel="Configured"
                        badLabel="Not configured"
                      />
                    </li>
                    <li className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-slate-600">
                        OpenAI vision model: {data.system_health_overview.ai_services.openai_vision_model}
                      </span>
                      <ConfigStatus
                        ok={data.system_health_overview.ai_services.openai_vision === 'configured'}
                        okLabel="Configured"
                        badLabel="Not configured"
                      />
                    </li>
                  </ul>
                  <p className="mt-2 text-[11px] text-slate-500">
                    Secrets are never exposed. Status reflects whether backend configuration is present.
                  </p>
                </div>
                <div className="grid gap-2 sm:grid-cols-2">
                  <div className="rounded-xl border border-slate-200 p-3">
                    <p className="text-xs text-slate-500">AI jobs</p>
                    <p className="mt-1 text-xs text-slate-700">
                      Pending {data.system_health_overview.ai_jobs.pending} | Processing{' '}
                      {data.system_health_overview.ai_jobs.processing} | Failed{' '}
                      {data.system_health_overview.ai_jobs.failed} | Completed{' '}
                      {data.system_health_overview.ai_jobs.completed}
                    </p>
                  </div>
                  <div className="rounded-xl border border-slate-200 p-3">
                    <p className="flex items-center gap-1 text-xs text-slate-500">
                      <Camera size={12} aria-hidden="true" /> Evidence workflow
                    </p>
                    <p className="mt-1 text-xs text-slate-700">
                      {data.system_health_overview.evidence_requests.total} requests |{' '}
                      {data.system_health_overview.evidence_submissions.total} submissions
                    </p>
                    <div className="mt-1.5">
                      <BreakdownChips data={data.system_health_overview.evidence_requests.by_status} />
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <div className="grid gap-3 lg:grid-cols-2">
            <p className="flex items-start gap-2 rounded-xl border border-blue-200 bg-blue-50 p-3 text-xs leading-5 text-blue-900">
              <CheckCircle2 size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
              <span>
                Read-only admin oversight. Workflow mutations, evidence decisions and recommendation
                reviews remain restricted to approved authority officers.
              </span>
            </p>
            <HotspotDisclaimer text={data.labels?.hotspot_disclaimer} />
          </div>

          <p className="text-xs text-slate-500">
            Generated {formatDateTime(data.generated_at)} from live database records.
          </p>
        </>
      )}
    </div>
  )
}

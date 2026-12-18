import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  Bell,
  Camera,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  Map,
  MapPin,
  RefreshCw,
  Search,
  ShieldAlert,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../services/api'
import { getAuthorityDashboard } from '../services/intelligence'
import type { AuthorityDashboardResponse } from '../types/intelligence'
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

export function AuthorityDashboard() {
  const { profile, session } = useAuth()
  const token = session?.access_token
  const [data, setData] = useState<AuthorityDashboardResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    getAuthorityDashboard(token)
      .then((result) => {
        if (cancelled) return
        setData(result)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load the authority dashboard.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, refreshKey])

  if (loading && !data) return <Loading label="Loading authority dashboard..." />

  const stats = data?.stats

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">Authority dashboard</p>
          <h1 className="mt-1 text-2xl font-bold text-slate-950">
            Welcome, {profile?.full_name || 'Authority'}
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">
            Live overview of complaints, preliminary risk discoveries, authority investigations,
            evidence requests, AI recommendations awaiting review and recent authority activity.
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

      {stats && (
        <>
          <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Authority statistics">
            <StatCard
              label="Total complaints"
              value={stats.total_complaints}
              icon={FileText}
              tone="blue"
            />
            <StatCard
              label="Risk discoveries"
              value={stats.total_risk_discoveries}
              icon={ShieldAlert}
              tone="violet"
              hint="Preliminary - requires authority review"
            />
            <StatCard
              label="High-risk locations"
              value={stats.high_risk_locations}
              icon={AlertTriangle}
              tone="orange"
            />
            <StatCard
              label="Critical-risk locations"
              value={stats.critical_risk_locations}
              icon={AlertTriangle}
              tone="red"
            />
            <StatCard
              label="Pending investigations"
              value={stats.pending_investigations}
              icon={ClipboardCheck}
              tone="amber"
              hint="Awaiting authority approval"
            />
            <StatCard
              label="Active investigations"
              value={stats.active_investigations}
              icon={Search}
              tone="blue"
            />
            <StatCard
              label="Completed investigations"
              value={stats.completed_investigations}
              icon={CheckCircle2}
              tone="emerald"
            />
            <StatCard
              label="Pending evidence requests"
              value={stats.pending_evidence_requests}
              icon={Camera}
              tone="teal"
              hint="Open and not expired"
            />
            <StatCard
              label="Recommendations awaiting review"
              value={stats.recommendations_awaiting_review}
              icon={ClipboardCheck}
              tone="violet"
              hint="AI recommendations are never auto-approved"
            />
          </section>

          <nav className="flex flex-wrap gap-2" aria-label="Authority quick links">
            <Link
              to="/authority/map"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 px-3 text-sm font-semibold text-blue-800 hover:bg-blue-100"
            >
              <MapPin size={15} aria-hidden="true" /> Risk Map
            </Link>
            <Link
              to="/authority/analytics"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <BarChart3 size={15} aria-hidden="true" /> Analytics &amp; Reports
            </Link>
            <Link
              to="/authority/recommendations"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <ClipboardCheck size={15} aria-hidden="true" /> Recommendations
            </Link>
            <Link
              to="/authority/investigations"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Search size={15} aria-hidden="true" /> Investigations
            </Link>
            <Link
              to="/authority/risks"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <ShieldAlert size={15} aria-hidden="true" /> Risk Discoveries
            </Link>
            <Link
              to="/authority/reports"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <FileText size={15} aria-hidden="true" /> Report Management
            </Link>
            <Link
              to="/authority/notifications"
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Bell size={15} aria-hidden="true" /> Notifications
            </Link>
          </nav>

          {data.labels?.disclaimer && (
            <p className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
              {data.labels.disclaimer}
            </p>
          )}

          <div className="grid gap-4 xl:grid-cols-2">
            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                  <ShieldAlert size={19} className="text-orange-600" aria-hidden="true" /> Recent risk
                  discoveries
                </h2>
                <Link
                  to="/authority/risks"
                  className="text-xs font-semibold text-blue-700 hover:underline"
                >
                  View all
                </Link>
              </div>
              {data.recent_risk_discoveries.length === 0 ? (
                <div className="mt-3">
                  <EmptyState
                    icon={ShieldAlert}
                    title="No risk discoveries yet"
                    description="Preliminary risk discoveries appear here after complaint groups are analysed and reviewed."
                  />
                </div>
              ) : (
                <ul className="mt-3 space-y-2">
                  {data.recent_risk_discoveries.map((item) => (
                    <li key={item.id} className="rounded-xl border border-slate-200 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <Link
                          to={`/authority/risks?focus=${item.id}`}
                          className="min-w-0 font-semibold text-slate-900 hover:text-blue-700"
                        >
                          {item.title}
                        </Link>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {item.risk_level && (
                            <RiskLevelBadge level={item.risk_level} showPreliminary={false} />
                          )}
                          {item.discovery_status && (
                            <DiscoveryStatusBadge status={item.discovery_status} />
                          )}
                        </div>
                      </div>
                      <p className="mt-1 text-xs text-slate-500">
                        {item.risk_category || 'Uncategorised'} | score {item.risk_score ?? '-'}/100
                        | {item.supporting_complaint_count} supporting complaint
                        {item.supporting_complaint_count === 1 ? '' : 's'} |{' '}
                        {item.location_label || 'Location not recorded'}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        {item.investigation_id && item.investigation_status && (
                          <Link
                            to={`/authority/investigations?focus=${item.investigation_id}`}
                            className="inline-flex items-center gap-1 font-semibold text-blue-700 hover:underline"
                          >
                            <InvestigationStatusBadge status={item.investigation_status} />
                          </Link>
                        )}
                        <span>Updated {formatDateTime(item.updated_at)}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                  <Activity size={19} className="text-blue-600" aria-hidden="true" /> Latest
                  investigation updates
                </h2>
                <Link
                  to="/authority/investigations"
                  className="text-xs font-semibold text-blue-700 hover:underline"
                >
                  Open investigations
                </Link>
              </div>
              {data.latest_investigation_updates.length === 0 ? (
                <div className="mt-3">
                  <EmptyState
                    icon={Search}
                    title="No investigations yet"
                    description="Investigation proposals require authority approval before any work begins."
                  />
                </div>
              ) : (
                <ul className="mt-3 space-y-2">
                  {data.latest_investigation_updates.map((item) => (
                    <li key={item.id} className="rounded-xl border border-slate-200 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <Link
                          to={`/authority/investigations?focus=${item.id}`}
                          className="min-w-0 font-semibold text-slate-900 hover:text-blue-700"
                        >
                          {item.title}
                        </Link>
                        <InvestigationStatusBadge status={item.investigation_status} />
                      </div>
                      <p className="mt-1 text-xs text-slate-500">
                        Priority {item.priority} |{' '}
                        {item.risk_discovery_title || item.location_label || 'No linked discovery'} |
                        Assigned to {item.assigned_authority_name || 'Unassigned'}
                      </p>
                      <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        <span>Updated {formatDateTime(item.updated_at)}</span>
                        {item.has_conclusion && (
                          <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-semibold text-emerald-700">
                            Conclusion recorded
                          </span>
                        )}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                  <AlertTriangle size={19} className="text-red-600" aria-hidden="true" /> High-priority
                  locations
                </h2>
                <Link
                  to="/authority/map"
                  className="text-xs font-semibold text-blue-700 hover:underline"
                >
                  View on map
                </Link>
              </div>
              {data.high_priority_locations.length === 0 ? (
                <div className="mt-3">
                  <EmptyState
                    icon={MapPin}
                    title="No high or critical risk locations"
                    description="Locations rated high or critical by preliminary risk discovery will be listed here."
                  />
                </div>
              ) : (
                <ul className="mt-3 space-y-2">
                  {data.high_priority_locations.map((item) => (
                    <li key={item.id} className="rounded-xl border border-slate-200 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <Link
                          to={`/authority/risks?focus=${item.id}`}
                          className="min-w-0 font-semibold text-slate-900 hover:text-blue-700"
                        >
                          {item.title}
                        </Link>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {item.risk_level && (
                            <RiskLevelBadge level={item.risk_level} showPreliminary={false} />
                          )}
                          <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-semibold text-slate-700">
                            {item.risk_score ?? '-'}/100
                          </span>
                        </div>
                      </div>
                      <p className="mt-1 text-xs text-slate-500">
                        {item.risk_category || 'Uncategorised'} |{' '}
                        {item.location_label || 'Location not recorded'} |{' '}
                        {item.latitude != null && item.longitude != null
                          ? `${item.latitude.toFixed(5)}, ${item.longitude.toFixed(5)}`
                          : 'Coordinates unavailable'}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        {item.discovery_status && (
                          <DiscoveryStatusBadge status={item.discovery_status} />
                        )}
                        <span>
                          {item.supporting_complaint_count} supporting complaint
                          {item.supporting_complaint_count === 1 ? '' : 's'}
                        </span>
                        {item.investigation_status && (
                          <span>Investigation: {item.investigation_status_label || item.investigation_status}</span>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Activity size={19} className="text-violet-600" aria-hidden="true" /> Recent authority
                activities
              </h2>
              {data.recent_authority_activities.length === 0 ? (
                <div className="mt-3">
                  <EmptyState
                    icon={Activity}
                    title="No authority activity yet"
                    description="Investigation workflow changes and recommendation reviews are recorded here."
                  />
                </div>
              ) : (
                <ul className="mt-3 space-y-2">
                  {data.recent_authority_activities.map((item) => {
                    const details = item.details ?? {}
                    const recommendationId =
                      typeof details.recommendation_id === 'string'
                        ? details.recommendation_id
                        : null
                    const recommendationTitle =
                      typeof details.recommendation_title === 'string'
                        ? details.recommendation_title
                        : null
                    const riskDiscoveryId =
                      typeof details.risk_discovery_id === 'string'
                        ? details.risk_discovery_id
                        : null
                    const targetLink =
                      item.source === 'recommendation'
                        ? '/authority/recommendations'
                        : item.investigation_id
                          ? `/authority/investigations?focus=${item.investigation_id}`
                          : null
                    return (
                      <li key={item.id} className="rounded-xl border border-slate-200 p-3">
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <p className="text-sm font-semibold text-slate-900">
                            {activityActionLabel(item.action)}
                            {item.source === 'recommendation' && (
                              <span className="ml-2 rounded-full border border-violet-200 bg-violet-50 px-2 py-0.5 text-xs font-medium text-violet-800">
                                AI recommendation
                              </span>
                            )}
                          </p>
                          {targetLink && (
                            <Link
                              to={targetLink}
                              className="inline-flex items-center gap-1 text-xs font-semibold text-blue-700 hover:underline"
                            >
                              Open <ArrowUpRight size={12} aria-hidden="true" />
                            </Link>
                          )}
                        </div>
                        <p className="mt-1 text-xs text-slate-500">
                          {item.actor?.full_name || 'System'} | {formatDateTime(item.created_at)}
                        </p>
                        {recommendationTitle && (
                          <p className="mt-1 text-xs text-slate-600">
                            {recommendationTitle}
                            {recommendationId ? ` (${recommendationId.slice(0, 8)})` : ''}
                          </p>
                        )}
                        {item.reason && (
                          <p className="mt-1 text-xs text-slate-600">{item.reason}</p>
                        )}
                        {riskDiscoveryId && !recommendationTitle && (
                          <Link
                            to={`/authority/risks?focus=${riskDiscoveryId}`}
                            className="mt-1 inline-flex text-xs font-semibold text-blue-700 hover:underline"
                          >
                            Open related risk discovery
                          </Link>
                        )}
                      </li>
                    )
                  })}
                </ul>
              )}
            </section>
          </div>

          <div className="grid gap-3 lg:grid-cols-2">
            <HotspotDisclaimer text={data.labels?.hotspot_disclaimer} />
            <RecommendationDisclaimer labels={data.labels} />
          </div>

          <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
            <h2 className="text-sm font-bold text-slate-900">Related workspaces</h2>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              <Link
                to="/authority/ai"
                className="flex min-h-11 items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-100"
              >
                AI Insights <ArrowUpRight size={14} aria-hidden="true" />
              </Link>
              <Link
                to="/authority/map"
                className="flex min-h-11 items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-100"
              >
                Interactive Risk Map <Map size={14} aria-hidden="true" />
              </Link>
              <Link
                to="/authority/recommendations"
                className="flex min-h-11 items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-100"
              >
                Review Recommendations <ClipboardCheck size={14} aria-hidden="true" />
              </Link>
            </div>
          </section>

          <p className="text-xs text-slate-500">
            Generated {formatDateTime(data.generated_at)} from live database records.
          </p>
        </>
      )}
    </div>
  )
}

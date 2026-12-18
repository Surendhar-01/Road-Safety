import { useEffect, useState } from 'react'
import {
  Bell,
  Bot,
  Camera,
  FileText,
  Layers,
  MapPin,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { supabase } from '../services/supabase'
import { useAuth } from '../hooks/useAuth'
import { Loading } from '../components/Loading'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { getMyAiAnalyses } from '../services/ai'
import { getErrorMessage } from '../services/api'
import { getEvidenceRequests, getInvestigations, getRisks } from '../services/risks'
import { getNotifications } from '../services/notifications'
import type { AiMyAnalysesResponse } from '../types/ai'
import type {
  AppNotification,
  EvidenceRequest,
  Investigation,
  RiskDiscoverySummary,
} from '../types/risks'
import { AiSourceLegend, AiStatusBadge, RiskLevelBadge } from '../components/ai/AiUi'
import {
  DiscoveryStatusBadge,
  EvidenceRequestStatusBadge,
  InvestigationStatusBadge,
  PriorityBadge,
} from '../components/risks/RiskUi'
import { formatDateTime } from '../utils/ai'

interface Phase5Summary {
  unreadNotifications: number
  activeEvidenceRequests: number
  linkedInvestigations: number
  discoveries: number
}

interface Phase5Details {
  recentRisks: RiskDiscoverySummary[]
  investigations: Investigation[]
  evidenceRequests: EvidenceRequest[]
  notifications: AppNotification[]
}

interface RecentReport {
  id: string
  title: string
  status: string
  created_at: string
}

interface DashboardData {
  reports: RecentReport[]
  counts: {
    total: number
    underReview: number
    investigating: number
    resolved: number
  }
}

const EMPTY_DATA: DashboardData = {
  reports: [],
  counts: { total: 0, underReview: 0, investigating: 0, resolved: 0 },
}

const EMPTY_DETAILS: Phase5Details = {
  recentRisks: [],
  investigations: [],
  evidenceRequests: [],
  notifications: [],
}

function byUpdatedDesc<T extends { updated_at?: string | null; created_at?: string | null }>(
  items: T[],
): T[] {
  return [...items].sort((a, b) => {
    const aTime = new Date(a.updated_at || a.created_at || 0).getTime()
    const bTime = new Date(b.updated_at || b.created_at || 0).getTime()
    return bTime - aTime
  })
}

export function CitizenDashboard() {
  const { session, profile } = useAuth()
  const [data, setData] = useState<DashboardData | null>(null)
  const [error, setError] = useState('')
  const [aiData, setAiData] = useState<AiMyAnalysesResponse | null>(null)
  const [aiError, setAiError] = useState('')
  const [aiLoading, setAiLoading] = useState(true)
  const [aiRefreshKey, setAiRefreshKey] = useState(0)
  const [phase5, setPhase5] = useState<Phase5Summary | null>(null)
  const [phase5Details, setPhase5Details] = useState<Phase5Details>(EMPTY_DETAILS)
  const [phase5Error, setPhase5Error] = useState('')
  const [phase5Loading, setPhase5Loading] = useState(true)
  const [phase5RefreshKey, setPhase5RefreshKey] = useState(0)
  const userId = session?.user.id
  const token = session?.access_token

  useEffect(() => {
    if (!supabase || !userId) return
    let cancelled = false
    const client = supabase

    Promise.all([
      client
        .from('complaints')
        .select('id,title,status,created_at')
        .eq('user_id', userId)
        .order('created_at', { ascending: false })
        .limit(5),
      client.from('complaints').select('status').eq('user_id', userId),
    ])
      .then(([recent, statuses]) => {
        if (cancelled) return
        const firstError = recent.error ?? statuses.error
        if (firstError) {
          setError(firstError.message)
          setData(EMPTY_DATA)
          return
        }
        const allStatuses = (statuses.data ?? []).map((row) => row.status as string)
        setError('')
        setData({
          reports: (recent.data ?? []) as RecentReport[],
          counts: {
            total: allStatuses.length,
            underReview: allStatuses.filter((status) => status === 'under_review').length,
            investigating: allStatuses.filter(
              (status) => status === 'investigation_required' || status === 'investigating',
            ).length,
            resolved: allStatuses.filter((status) => status === 'resolved').length,
          },
        })
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(requestError instanceof Error ? requestError.message : 'Could not load dashboard data.')
        setData(EMPTY_DATA)
      })

    return () => {
      cancelled = true
    }
  }, [userId])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    getMyAiAnalyses(token, 5)
      .then((result) => {
        if (cancelled) return
        setAiData(result)
        setAiError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setAiError(getErrorMessage(requestError, 'Could not load AI insights for your reports.'))
      })
      .finally(() => {
        if (!cancelled) setAiLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, aiRefreshKey])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setPhase5Loading(true)
    const summaries = [
      getNotifications(token, { limit: 5 }),
      getEvidenceRequests(token, { limit: 100 }),
      getInvestigations(token, { limit: 100 }),
      getRisks(token, { limit: 100 }),
    ] as const
    Promise.allSettled(summaries)
      .then((results) => {
        if (cancelled) return
        const [notifications, requests, investigations, risks] = results
        const notificationsValue =
          notifications.status === 'fulfilled' ? notifications.value : null
        const requestsValue = requests.status === 'fulfilled' ? requests.value : null
        const investigationsValue =
          investigations.status === 'fulfilled' ? investigations.value : null
        const risksValue = risks.status === 'fulfilled' ? risks.value : null
        setPhase5({
          unreadNotifications: notificationsValue?.unread_count ?? 0,
          activeEvidenceRequests:
            requestsValue?.evidence_requests.filter(
              (request) => request.request_status === 'open' && !request.is_expired,
            ).length ?? 0,
          linkedInvestigations: investigationsValue?.count ?? 0,
          discoveries: risksValue?.count ?? 0,
        })
        setPhase5Details({
          recentRisks: byUpdatedDesc(risksValue?.risks ?? []).slice(0, 5),
          investigations: byUpdatedDesc(investigationsValue?.investigations ?? []).slice(0, 5),
          evidenceRequests: byUpdatedDesc(requestsValue?.evidence_requests ?? []).slice(0, 5),
          notifications: (notificationsValue?.notifications ?? []).slice(0, 5),
        })
        setPhase5Error(
          results.some((result) => result.status === 'rejected')
            ? 'Some risk discovery or investigation summaries could not be loaded.'
            : '',
        )
      })
      .finally(() => {
        if (!cancelled) setPhase5Loading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, phase5RefreshKey])

  if (userId && !data) return <Loading label="Loading dashboard..." />
  const dashboard = data ?? EMPTY_DATA
  const cards = [
    ['Total reports', dashboard.counts.total, FileText],
    ['Reports under review', dashboard.counts.underReview, Search],
    ['Investigations', dashboard.counts.investigating, MapPin],
    ['Resolved reports', dashboard.counts.resolved, ShieldCheck],
  ] as const
  const aiItems = aiData?.items ?? []
  const hasPhase5Details =
    phase5Details.recentRisks.length > 0 ||
    phase5Details.investigations.length > 0 ||
    phase5Details.evidenceRequests.length > 0 ||
    phase5Details.notifications.length > 0

  return (
    <div className="space-y-6">
      <div>
        <p className="text-sm text-slate-500">Citizen dashboard</p>
        <h1 className="mt-1 text-2xl font-bold text-slate-950">
          Welcome, {profile?.full_name || 'Citizen'}
        </h1>
      </div>
      {error && <ErrorState message={error} />}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map(([label, value, Icon]) => (
          <article key={label} className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex items-center justify-between">
              <p className="text-sm text-slate-500">{label}</p>
              <Icon className="text-blue-600" size={20} />
            </div>
            <p className="mt-3 text-3xl font-bold text-slate-950">{value}</p>
          </article>
        ))}
      </div>
      <section>
        <h2 className="mb-4 text-lg font-bold text-slate-950">Recent reports</h2>
        {dashboard.reports.length === 0 ? (
          <EmptyState
            icon={FileText}
            title="No reports yet"
            description="You have not submitted any reports."
          />
        ) : (
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
            <table className="min-w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-4 py-3">Title</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Date</th>
                </tr>
              </thead>
              <tbody>
                {dashboard.reports.map((report) => (
                  <tr key={report.id} className="border-b border-slate-100 last:border-0">
                    <td className="px-4 py-3 font-medium text-slate-800">
                      <Link to={`/citizen/reports/${report.id}`} className="hover:text-blue-700">
                        {report.title}
                      </Link>
                    </td>
                    <td className="px-4 py-3 capitalize text-slate-600">
                      {report.status.replaceAll('_', ' ')}
                    </td>
                    <td className="px-4 py-3 text-slate-500">
                      {new Date(report.created_at).toLocaleDateString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section
        className="rounded-2xl border border-slate-200 bg-white p-5"
        aria-label="Risk discoveries and investigations"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <ShieldAlert size={20} className="text-blue-600" aria-hidden="true" /> Risk discoveries
              &amp; investigations
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Preliminary AI risk discoveries linked to your reports, authority investigations,
              optional requests for additional evidence, final authority findings and your latest
              notifications. Only information linked to your own reports is shown.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setPhase5Loading(true)
              setPhase5RefreshKey((key) => key + 1)
            }}
            className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw size={15} className={phase5Loading ? 'animate-spin' : ''} aria-hidden="true" />{' '}
            Refresh
          </button>
        </div>
        {phase5Error && (
          <div className="mt-3">
            <ErrorState message={phase5Error} />
          </div>
        )}
        {phase5Loading && !phase5 ? (
          <p className="mt-4 text-sm text-slate-500" role="status">
            Loading risk discoveries and investigations...
          </p>
        ) : (
          <>
            <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {(
                [
                  ['Linked discoveries', phase5?.discoveries ?? 0, ShieldAlert],
                  ['Linked investigations', phase5?.linkedInvestigations ?? 0, Search],
                  ['Active evidence requests', phase5?.activeEvidenceRequests ?? 0, Camera],
                  ['Unread notifications', phase5?.unreadNotifications ?? 0, Bell],
                ] as Array<[string, number, typeof ShieldAlert]>
              ).map(([label, value, Icon]) => (
                <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex items-center justify-between">
                    <p className="text-xs text-slate-500">{label}</p>
                    <Icon size={16} className="text-blue-600" aria-hidden="true" />
                  </div>
                  <p className="mt-1 text-2xl font-bold text-slate-950">{value}</p>
                </div>
              ))}
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <Link
                to="/citizen/risks"
                className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                <ShieldAlert size={15} aria-hidden="true" /> View risk discoveries
              </Link>
              <Link
                to="/citizen/investigations"
                className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                <Camera size={15} aria-hidden="true" /> Investigations &amp; evidence requests
              </Link>
              <Link
                to="/citizen/notifications"
                className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                <Bell size={15} aria-hidden="true" /> Notifications
              </Link>
            </div>

            {hasPhase5Details && (
              <div className="mt-5 grid gap-4 xl:grid-cols-2">
                <div className="rounded-xl border border-slate-200 p-4">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <ShieldAlert size={15} className="text-orange-600" aria-hidden="true" /> Linked
                    risk discoveries
                  </h3>
                  {phase5Details.recentRisks.length === 0 ? (
                    <p className="mt-2 text-sm text-slate-500">
                      No risk discoveries linked to your reports yet.
                    </p>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {phase5Details.recentRisks.map((risk) => (
                        <li key={risk.id} className="rounded-lg border border-slate-200 p-3">
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <Link
                              to={`/citizen/risks?focus=${risk.id}`}
                              className="min-w-0 text-sm font-semibold text-slate-900 hover:text-blue-700"
                            >
                              {risk.title}
                            </Link>
                            <div className="flex flex-wrap items-center gap-1.5">
                              {risk.risk_level && (
                                <RiskLevelBadge level={risk.risk_level} showPreliminary={false} />
                              )}
                              <DiscoveryStatusBadge status={risk.discovery_status} />
                            </div>
                          </div>
                          <p className="mt-1 text-xs text-slate-500">
                            {risk.risk_category || 'Uncategorised'} |{' '}
                            {risk.supporting_complaint_count} supporting report
                            {risk.supporting_complaint_count === 1 ? '' : 's'} |{' '}
                            {risk.location_label || 'Location not recorded'}
                          </p>
                          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                            {risk.investigation_status && (
                              <InvestigationStatusBadge status={risk.investigation_status} />
                            )}
                            <span>Updated {formatDateTime(risk.updated_at)}</span>
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="rounded-xl border border-slate-200 p-4">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <Search size={15} className="text-blue-600" aria-hidden="true" /> Investigation
                    progress &amp; final authority findings
                  </h3>
                  {phase5Details.investigations.length === 0 ? (
                    <p className="mt-2 text-sm text-slate-500">
                      No investigations linked to your reports yet. Authority review is always required.
                    </p>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {phase5Details.investigations.map((investigation) => (
                        <li key={investigation.id} className="rounded-lg border border-slate-200 p-3">
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <Link
                              to="/citizen/investigations"
                              className="min-w-0 text-sm font-semibold text-slate-900 hover:text-blue-700"
                            >
                              {investigation.title}
                            </Link>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <InvestigationStatusBadge status={investigation.investigation_status} />
                              <PriorityBadge priority={investigation.priority} />
                            </div>
                          </div>
                          <p className="mt-1 text-xs text-slate-500">
                            Updated {formatDateTime(investigation.updated_at)}
                          </p>
                          {investigation.investigation_status === 'completed' && (
                            <div className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 p-2 text-xs leading-5 text-emerald-900">
                              <p className="font-semibold">Final authority finding</p>
                              <p className="mt-0.5">
                                {investigation.conclusion ||
                                  'Investigation completed. No written conclusion has been published yet.'}
                              </p>
                            </div>
                          )}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="rounded-xl border border-slate-200 p-4">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <Camera size={15} className="text-teal-600" aria-hidden="true" /> Evidence request
                    updates
                  </h3>
                  {phase5Details.evidenceRequests.length === 0 ? (
                    <p className="mt-2 text-sm text-slate-500">
                      No evidence requests have been published for your linked investigations.
                    </p>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {phase5Details.evidenceRequests.map((request) => (
                        <li key={request.id} className="rounded-lg border border-slate-200 p-3">
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <p className="text-sm font-semibold text-slate-900">
                              {request.investigation_title ||
                                request.requested_evidence_type_label ||
                                'Evidence request'}
                            </p>
                            <EvidenceRequestStatusBadge status={request.is_expired ? 'expired' : request.request_status} />
                          </div>
                          <p className="mt-1 text-xs text-slate-600">
                            {request.request_description}
                          </p>
                          <p className="mt-1 text-xs text-slate-500">
                            {request.requested_evidence_type_label} |{' '}
                            {request.target_area_label || 'Area not specified'} | Updated{' '}
                            {formatDateTime(request.updated_at || request.created_at)}
                            {request.expires_at ? ` | Expires ${formatDateTime(request.expires_at)}` : ''}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div className="rounded-xl border border-slate-200 p-4">
                  <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                    <Bell size={15} className="text-violet-600" aria-hidden="true" /> Latest
                    notifications
                  </h3>
                  {phase5Details.notifications.length === 0 ? (
                    <p className="mt-2 text-sm text-slate-500">No notifications yet.</p>
                  ) : (
                    <ul className="mt-2 space-y-2">
                      {phase5Details.notifications.map((notification) => (
                        <li
                          key={notification.id}
                          className={`rounded-lg border p-3 ${
                            notification.is_read
                              ? 'border-slate-200'
                              : 'border-blue-200 bg-blue-50/50'
                          }`}
                        >
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <p className="text-sm font-semibold text-slate-900">
                              {notification.title}
                            </p>
                            {!notification.is_read && (
                              <span className="rounded-full border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-800">
                                Unread
                              </span>
                            )}
                          </div>
                          <p className="mt-1 text-xs leading-5 text-slate-600">
                            {notification.message}
                          </p>
                          <p className="mt-1 text-xs text-slate-500">
                            {formatDateTime(notification.created_at)}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                  <Link
                    to="/citizen/notifications"
                    className="mt-2 inline-flex text-xs font-semibold text-blue-700 hover:underline"
                  >
                    Open all notifications
                  </Link>
                </div>
              </div>
            )}

            {(phase5?.discoveries ?? 0) === 0 &&
              (phase5?.activeEvidenceRequests ?? 0) === 0 &&
              (phase5?.linkedInvestigations ?? 0) === 0 && (
                <p className="mt-3 text-sm text-slate-500">
                  No risk discoveries or investigations linked to your reports yet. AI may propose
                  discoveries when similar reports are grouped; authority review is always required.
                </p>
              )}
          </>
        )}
      </section>

      <section
        className="rounded-2xl border border-violet-200 bg-white p-5"
        aria-label="AI insights on your reports"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <Bot size={20} className="text-violet-600" aria-hidden="true" /> AI insights on your
              reports
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              AI analysis runs in the background after you submit a report or photo. Results are
              preliminary and are not authority-verified.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setAiLoading(true)
              setAiRefreshKey((key) => key + 1)
            }}
            className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw size={15} className={aiLoading ? 'animate-spin' : ''} aria-hidden="true" />{' '}
            Refresh
          </button>
        </div>
        <AiSourceLegend labels={aiData?.labels} className="mt-3" />
        {aiError && (
          <div className="mt-3">
            <ErrorState message={aiError} />
          </div>
        )}
        {aiLoading && !aiData ? (
          <p className="mt-4 text-sm text-slate-500" role="status">
            Loading AI insights...
          </p>
        ) : aiItems.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">
            No AI insights yet. Submit a report and its preliminary analysis will appear here.
          </p>
        ) : (
          <div className="mt-4 grid gap-3 lg:grid-cols-2">
            {aiItems.map((item) => (
              <article key={item.complaint_id} className="rounded-xl border border-slate-200 p-4">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <Link
                    to={`/citizen/reports/${item.complaint_id}`}
                    className="min-w-0 font-semibold text-slate-900 hover:text-blue-700"
                  >
                    {item.complaint_title}
                  </Link>
                  <AiStatusBadge status={item.status} />
                </div>
                {item.status === 'completed' && (
                  <div className="mt-2 space-y-2">
                    {(item.summary || item.main_issue) && (
                      <p className="text-sm leading-6 text-slate-600">
                        {item.summary || item.main_issue}
                      </p>
                    )}
                    <div className="flex flex-wrap items-center gap-2">
                      {item.risk && (
                        <>
                          <span className="text-xs text-slate-500">
                            AI preliminary risk{' '}
                            <strong className="text-slate-800">
                              {item.risk.risk_score ?? '-'}/100
                            </strong>
                          </span>
                          <RiskLevelBadge level={item.risk.risk_level} />
                        </>
                      )}
                      {item.related_group && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs text-violet-800">
                          <Layers size={12} aria-hidden="true" />
                          Related group: {item.related_group.group_title} |{' '}
                          {item.related_group.member_count} report
                          {item.related_group.member_count === 1 ? '' : 's'}
                        </span>
                      )}
                    </div>
                    {item.human_review_required && (
                      <p className="text-xs text-amber-800">
                        Flagged for human review by the authority.
                      </p>
                    )}
                  </div>
                )}
                {item.status === 'failed' && (
                  <p className="mt-2 text-sm text-red-700">
                    AI analysis failed{item.error_code ? ` (${item.error_code})` : ''}. Open the
                    report to retry - your complaint is safely stored.
                  </p>
                )}
                {(item.status === 'pending' || item.status === 'processing') && (
                  <p className="mt-2 text-sm text-blue-700">
                    AI analysis is {item.status === 'pending' ? 'queued' : 'in progress'} in the
                    background.
                  </p>
                )}
                <Link
                  to={`/citizen/reports/${item.complaint_id}`}
                  className="mt-3 inline-flex text-xs font-semibold text-blue-700 hover:underline"
                >
                  Open report &amp; AI details
                </Link>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

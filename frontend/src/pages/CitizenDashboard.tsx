import { useEffect, useState } from 'react'
import { Bot, FileText, Layers, MapPin, RefreshCw, Search, ShieldCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import { supabase } from '../services/supabase'
import { useAuth } from '../hooks/useAuth'
import { Loading } from '../components/Loading'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { getMyAiAnalyses } from '../services/ai'
import { getErrorMessage } from '../services/api'
import type { AiMyAnalysesResponse } from '../types/ai'
import { AiSourceLegend, AiStatusBadge, RiskLevelBadge } from '../components/ai/AiUi'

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

export function CitizenDashboard() {
  const { session, profile } = useAuth()
  const [data, setData] = useState<DashboardData | null>(null)
  const [error, setError] = useState('')
  const [aiData, setAiData] = useState<AiMyAnalysesResponse | null>(null)
  const [aiError, setAiError] = useState('')
  const [aiLoading, setAiLoading] = useState(true)
  const [aiRefreshKey, setAiRefreshKey] = useState(0)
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

  if (userId && !data) return <Loading label="Loading dashboard..." />
  const dashboard = data ?? EMPTY_DATA
  const cards = [
    ['Total reports', dashboard.counts.total, FileText],
    ['Reports under review', dashboard.counts.underReview, Search],
    ['Investigations', dashboard.counts.investigating, MapPin],
    ['Resolved reports', dashboard.counts.resolved, ShieldCheck],
  ] as const
  const aiItems = aiData?.items ?? []

  return (
    <div className="space-y-6">
      <div><p className="text-sm text-slate-500">Citizen dashboard</p><h1 className="mt-1 text-2xl font-bold text-slate-950">Welcome, {profile?.full_name || 'Citizen'}</h1></div>
      {error && <ErrorState message={error} />}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{cards.map(([label, value, Icon]) => <article key={label} className="rounded-2xl border border-slate-200 bg-white p-5"><div className="flex items-center justify-between"><p className="text-sm text-slate-500">{label}</p><Icon className="text-blue-600" size={20} /></div><p className="mt-3 text-3xl font-bold text-slate-950">{value}</p></article>)}</div>
      <section><h2 className="mb-4 text-lg font-bold text-slate-950">Recent reports</h2>{dashboard.reports.length === 0 ? <EmptyState icon={FileText} title="No reports yet" description="You have not submitted any reports." /> : <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white"><table className="min-w-full text-left text-sm"><thead className="border-b border-slate-200 bg-slate-50 text-slate-500"><tr><th className="px-4 py-3">Title</th><th className="px-4 py-3">Status</th><th className="px-4 py-3">Date</th></tr></thead><tbody>{dashboard.reports.map((report) => <tr key={report.id} className="border-b border-slate-100 last:border-0"><td className="px-4 py-3 font-medium text-slate-800"><Link to={`/citizen/reports/${report.id}`} className="hover:text-blue-700">{report.title}</Link></td><td className="px-4 py-3 capitalize text-slate-600">{report.status.replaceAll('_', ' ')}</td><td className="px-4 py-3 text-slate-500">{new Date(report.created_at).toLocaleDateString()}</td></tr>)}</tbody></table></div>}</section>

      <section className="rounded-2xl border border-violet-200 bg-white p-5" aria-label="AI insights on your reports">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <Bot size={20} className="text-violet-600" aria-hidden="true" /> AI insights on your reports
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
            <RefreshCw size={15} className={aiLoading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh
          </button>
        </div>
        <AiSourceLegend labels={aiData?.labels} className="mt-3" />
        {aiError && <div className="mt-3"><ErrorState message={aiError} /></div>}
        {aiLoading && !aiData ? (
          <p className="mt-4 text-sm text-slate-500" role="status">Loading AI insights...</p>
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
                      <p className="text-sm leading-6 text-slate-600">{item.summary || item.main_issue}</p>
                    )}
                    <div className="flex flex-wrap items-center gap-2">
                      {item.risk && (
                        <>
                          <span className="text-xs text-slate-500">
                            AI preliminary risk{' '}
                            <strong className="text-slate-800">{item.risk.risk_score ?? '—'}/100</strong>
                          </span>
                          <RiskLevelBadge level={item.risk.risk_level} />
                        </>
                      )}
                      {item.related_group && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs text-violet-800">
                          <Layers size={12} aria-hidden="true" />
                          Related group: {item.related_group.group_title} · {item.related_group.member_count}{' '}
                          report{item.related_group.member_count === 1 ? '' : 's'}
                        </span>
                      )}
                    </div>
                    {item.human_review_required && (
                      <p className="text-xs text-amber-800">Flagged for human review by the authority.</p>
                    )}
                  </div>
                )}
                {item.status === 'failed' && (
                  <p className="mt-2 text-sm text-red-700">
                    AI analysis failed{item.error_code ? ` (${item.error_code})` : ''}. Open the report to
                    retry — your complaint is safely stored.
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
                  Open report & AI details
                </Link>
              </article>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

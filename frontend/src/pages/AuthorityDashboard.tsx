import { useEffect, useState } from 'react'
import { Bot, ClipboardCheck, FileText, Layers, MapPin, RefreshCw, Search, Sparkles } from 'lucide-react'
import { Link } from 'react-router-dom'
import { supabase } from '../services/supabase'
import { Loading } from '../components/Loading'
import { ErrorState } from '../components/ErrorState'
import { useAuth } from '../hooks/useAuth'
import { getAiAnalyses, getAiGroups } from '../services/ai'
import { getErrorMessage } from '../services/api'
import type { AiAnalysesResponse, AiGroupsResponse } from '../types/ai'
import { AiSourceLegend, AiStatusBadge, RiskLevelBadge } from '../components/ai/AiUi'
import { formatDateTime } from '../utils/ai'

interface DashboardCounts {
  complaints: number
  investigations: number
  groups: number
  recommendations: number
}

export function AuthorityDashboard() {
  const { profile, session } = useAuth()
  const token = session?.access_token
  const [counts, setCounts] = useState<DashboardCounts | null>(null)
  const [error, setError] = useState('')
  const [aiAnalyses, setAiAnalyses] = useState<AiAnalysesResponse | null>(null)
  const [aiGroups, setAiGroups] = useState<AiGroupsResponse | null>(null)
  const [aiError, setAiError] = useState('')
  const [aiLoading, setAiLoading] = useState(true)
  const [aiRefreshKey, setAiRefreshKey] = useState(0)

  useEffect(() => {
    if (!supabase) return
    let cancelled = false
    const client = supabase
    const countOf = (table: string) =>
      client.from(table).select('id', { count: 'exact', head: true })

    Promise.all([
      countOf('complaints'),
      countOf('investigations'),
      countOf('complaint_groups'),
      countOf('recommendations'),
    ])
      .then(([complaints, investigations, groups, recommendations]) => {
        if (cancelled) return
        const firstError =
          complaints.error ?? investigations.error ?? groups.error ?? recommendations.error
        if (firstError) {
          setError(firstError.message)
          setCounts({ complaints: 0, investigations: 0, groups: 0, recommendations: 0 })
          return
        }
        setError('')
        setCounts({
          complaints: complaints.count ?? 0,
          investigations: investigations.count ?? 0,
          groups: groups.count ?? 0,
          recommendations: recommendations.count ?? 0,
        })
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(requestError instanceof Error ? requestError.message : 'Could not load dashboard data.')
        setCounts({ complaints: 0, investigations: 0, groups: 0, recommendations: 0 })
      })

    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    Promise.all([getAiAnalyses(token, { limit: 100 }), getAiGroups(token, { limit: 100 })])
      .then(([analysesResult, groupsResult]) => {
        if (cancelled) return
        setAiAnalyses(analysesResult)
        setAiGroups(groupsResult)
        setAiError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setAiError(getErrorMessage(requestError, 'Could not load AI complaint insights.'))
      })
      .finally(() => {
        if (!cancelled) setAiLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, aiRefreshKey])

  if (!counts) return <Loading label="Loading authority dashboard..." />

  const cards = [
    ['Reports', counts.complaints, FileText],
    ['Under investigation', counts.investigations, Search],
    ['Risk areas', counts.groups, MapPin],
    ['Recommendations', counts.recommendations, ClipboardCheck],
  ] as const

  const analysisItems = aiAnalyses?.analyses ?? []
  const groups = aiGroups?.groups ?? []
  const inProgress = analysisItems.filter(
    (item) => item.status === 'pending' || item.status === 'processing',
  ).length
  const needsReview = analysisItems.filter(
    (item) => item.analysis?.human_review_required || item.risk_assessment?.human_review_required,
  ).length
  const highRisk = analysisItems.filter(
    (item) =>
      item.risk_assessment?.risk_level === 'high' ||
      item.risk_assessment?.risk_level === 'critical',
  ).length
  const recentAnalyses = [...analysisItems]
    .sort((a, b) => {
      const aTime = new Date(a.analysis?.analyzed_at || a.complaint?.created_at || 0).getTime()
      const bTime = new Date(b.analysis?.analyzed_at || b.complaint?.created_at || 0).getTime()
      return bTime - aTime
    })
    .slice(0, 4)

  return (
    <div className="space-y-6">
      <div><p className="text-sm text-slate-500">Authority dashboard</p><h1 className="mt-1 text-2xl font-bold text-slate-950">Welcome, {profile?.full_name || 'Authority'}</h1></div>
      {error && <ErrorState message={error} />}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{cards.map(([label, value, Icon]) => <article key={label} className="rounded-2xl border border-slate-200 bg-white p-5"><div className="flex items-center justify-between"><p className="text-sm text-slate-500">{label}</p><Icon className="text-emerald-600" size={20} /></div><p className="mt-3 text-3xl font-bold text-slate-950">{value}</p></article>)}</div>

      <section className="rounded-2xl border border-violet-200 bg-white p-5" aria-label="AI complaint insights">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <Bot size={20} className="text-violet-600" aria-hidden="true" /> AI complaint insights
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Preliminary AI analyses, groupings and risk estimates for human review. Nothing here is
              authority-verified.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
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
            <Link
              to="/authority/ai"
              className="inline-flex min-h-10 items-center gap-2 rounded-xl bg-violet-600 px-3 text-sm font-semibold text-white hover:bg-violet-700"
            >
              <Sparkles size={15} aria-hidden="true" /> Open AI Insights
            </Link>
          </div>
        </div>
        <AiSourceLegend labels={aiAnalyses?.labels} className="mt-3" />
        {aiError && <div className="mt-3"><ErrorState message={aiError} /></div>}
        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {[
            ['AI analyses', analysisItems.length],
            ['In progress', inProgress],
            ['Needs human review', needsReview],
            ['Complaint groups', groups.length],
          ].map(([label, value]) => (
            <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <p className="text-xs text-slate-500">{label}</p>
              <p className="mt-1 text-2xl font-bold text-slate-950">{value}</p>
            </div>
          ))}
        </div>
        {highRisk > 0 && (
          <p className="mt-3 text-xs text-orange-800">
            {highRisk} preliminar{highRisk === 1 ? 'y analysis is' : 'y analyses are'} rated high or
            critical risk by AI and should be reviewed first.
          </p>
        )}
        {aiLoading && !aiAnalyses ? (
          <p className="mt-4 text-sm text-slate-500" role="status">Loading AI complaint insights...</p>
        ) : recentAnalyses.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">
            No AI analyses yet. Analyses start automatically when citizens submit complaints.
          </p>
        ) : (
          <div className="mt-4">
            <h3 className="text-sm font-semibold text-slate-800">Recent AI analyses</h3>
            <div className="mt-2 grid gap-3 lg:grid-cols-2">
              {recentAnalyses.map((item) => (
                <article key={item.complaint_id} className="rounded-xl border border-slate-200 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <Link
                      to={`/authority/reports/${item.complaint_id}`}
                      className="min-w-0 font-semibold text-slate-900 hover:text-blue-700"
                    >
                      {item.complaint?.title || 'Complaint'}
                    </Link>
                    <AiStatusBadge status={item.status} />
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    {item.complaint?.category || 'Uncategorised'} · {item.complaint?.severity || 'unknown'}{' '}
                    severity · {item.complaint?.road_name || 'road not provided'}
                  </p>
                  {item.analysis?.text?.summary && (
                    <p className="mt-2 text-sm leading-6 text-slate-600">{item.analysis.text.summary}</p>
                  )}
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    {item.risk_assessment ? (
                      <>
                        <span className="text-xs text-slate-500">
                          Preliminary risk{' '}
                          <strong className="text-slate-800">{item.risk_assessment.risk_score ?? '—'}/100</strong>
                        </span>
                        <RiskLevelBadge level={item.risk_assessment.risk_level} />
                      </>
                    ) : (
                      <span className="text-xs text-slate-400">No risk score yet</span>
                    )}
                    {item.related_group && (
                      <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2 py-0.5 text-xs text-violet-800">
                        <Layers size={12} aria-hidden="true" />
                        {item.related_group.group_title} · {item.related_group.member_count}
                      </span>
                    )}
                  </div>
                  {item.analysis?.analyzed_at && (
                    <p className="mt-2 text-xs text-slate-400">
                      Analyzed {formatDateTime(item.analysis.analyzed_at)}
                    </p>
                  )}
                </article>
              ))}
            </div>
          </div>
        )}
      </section>
    </div>
  )
}

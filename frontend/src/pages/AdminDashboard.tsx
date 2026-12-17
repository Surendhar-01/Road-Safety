import { useEffect, useState } from 'react'
import { Activity, Bot, Cpu, FileText, Map, RefreshCw, Search, Settings, ShieldCheck, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { supabase } from '../services/supabase'
import { Loading } from '../components/Loading'
import { ErrorState } from '../components/ErrorState'
import { useAuth } from '../hooks/useAuth'
import { getAdminAiSummary } from '../services/ai'
import { getErrorMessage } from '../services/api'
import type { AiAdminSummary } from '../types/ai'

interface AdminCounts {
  citizens: number
  authorities: number
  reports: number
  investigations: number
  riskAreas: number
}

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

export function AdminDashboard() {
  const { profile, session } = useAuth()
  const token = session?.access_token
  const [counts, setCounts] = useState<AdminCounts | null>(null)
  const [error, setError] = useState('')
  const [aiSummary, setAiSummary] = useState<AiAdminSummary | null>(null)
  const [aiError, setAiError] = useState('')
  const [aiLoading, setAiLoading] = useState(true)
  const [aiRefreshKey, setAiRefreshKey] = useState(0)

  useEffect(() => {
    if (!supabase) return
    let cancelled = false
    const client = supabase
    const headCount = (table: string) =>
      client.from(table).select('id', { count: 'exact', head: true })

    Promise.all([
      client.from('profiles').select('id', { count: 'exact', head: true }).eq('role', 'citizen'),
      client.from('profiles').select('id', { count: 'exact', head: true }).eq('role', 'authority'),
      headCount('complaints'),
      headCount('investigations'),
      headCount('complaint_groups'),
    ])
      .then(([citizens, authorities, reports, investigations, riskAreas]) => {
        if (cancelled) return
        const firstError =
          citizens.error ?? authorities.error ?? reports.error ?? investigations.error ?? riskAreas.error
        if (firstError) {
          setError(firstError.message)
          setCounts({ citizens: 0, authorities: 0, reports: 0, investigations: 0, riskAreas: 0 })
          return
        }
        setError('')
        setCounts({
          citizens: citizens.count ?? 0,
          authorities: authorities.count ?? 0,
          reports: reports.count ?? 0,
          investigations: investigations.count ?? 0,
          riskAreas: riskAreas.count ?? 0,
        })
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(requestError instanceof Error ? requestError.message : 'Could not load dashboard data.')
        setCounts({ citizens: 0, authorities: 0, reports: 0, investigations: 0, riskAreas: 0 })
      })

    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    getAdminAiSummary(token)
      .then((summary) => {
        if (cancelled) return
        setAiSummary(summary)
        setAiError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setAiError(getErrorMessage(requestError, 'Could not load AI monitoring summary.'))
      })
      .finally(() => {
        if (!cancelled) setAiLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, aiRefreshKey])

  if (!counts) return <Loading label="Loading admin dashboard..." />

  const cards = [
    ['Citizens', counts.citizens, Users],
    ['Authorities', counts.authorities, ShieldCheck],
    ['Reports', counts.reports, FileText],
    ['Investigations', counts.investigations, Search],
    ['Risk areas', counts.riskAreas, Map],
    ['System', 'Secure', Settings],
  ] as const

  return (
    <div className="space-y-6">
      <div>
        <p className="text-sm text-slate-500">Admin dashboard</p>
        <h1 className="mt-1 text-2xl font-bold text-slate-950">
          Welcome, {profile?.full_name || 'Admin'}
        </h1>
      </div>
      {error && <ErrorState message={error} />}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {cards.map(([label, value, Icon]) => (
          <article key={label} className="rounded-2xl border border-slate-200 bg-white p-5">
            <div className="flex items-center justify-between">
              <p className="text-sm text-slate-500">{label}</p>
              <Icon className="text-violet-600" size={20} />
            </div>
            <p className="mt-3 text-3xl font-bold text-slate-950">{value}</p>
          </article>
        ))}
      </div>

      <section className="rounded-2xl border border-violet-200 bg-white p-5" aria-label="AI monitoring overview">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
              <Bot size={20} className="text-violet-600" aria-hidden="true" /> AI processing overview
            </h2>
            <p className="mt-1 text-xs text-slate-500">
              Background job status, successes/failures and model configuration. Secrets are never shown.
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
              to="/admin/ai"
              className="inline-flex min-h-10 items-center gap-2 rounded-xl bg-violet-600 px-3 text-sm font-semibold text-white hover:bg-violet-700"
            >
              <Activity size={15} aria-hidden="true" /> Open AI Monitoring
            </Link>
          </div>
        </div>
        {aiError && <div className="mt-3"><ErrorState message={aiError} /></div>}
        {aiLoading && !aiSummary ? (
          <p className="mt-4 text-sm text-slate-500" role="status">Loading AI monitoring overview...</p>
        ) : aiSummary ? (
          <div className="mt-4 space-y-4">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              {[
                ['AI jobs total', aiSummary.jobs.total],
                ['Jobs failed', aiSummary.jobs.failed],
                ['Jobs pending / processing', aiSummary.jobs.pending + aiSummary.jobs.processing],
                ['Jobs retried', aiSummary.jobs.retried_jobs],
                ['Analyses successful', aiSummary.analyses.successful],
                ['Needs human review', aiSummary.analyses.human_review_required],
                ['Complaint groups', aiSummary.groups.total_groups],
                ['Preliminary risk assessments', aiSummary.risk_assessments.total],
              ].map(([label, value]) => (
                <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="text-xs text-slate-500">{label}</p>
                  <p className="mt-1 text-2xl font-bold text-slate-950">{value}</p>
                </div>
              ))}
            </div>
            <div className="rounded-xl border border-slate-200 p-4">
              <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                <Cpu size={15} className="text-violet-600" aria-hidden="true" /> Model configuration status
              </h3>
              <ul className="mt-2 grid gap-2 text-sm sm:grid-cols-3">
                <li className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2">
                  <span className="text-slate-600">
                    Text: {aiSummary.models.text.provider} · {aiSummary.models.text.model}
                  </span>
                  <ConfigStatus ok={aiSummary.models.text.configured} okLabel="Configured" badLabel="Not configured" />
                </li>
                <li className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2">
                  <span className="text-slate-600">
                    Image: {aiSummary.models.image.provider} · {aiSummary.models.image.model}
                  </span>
                  <ConfigStatus ok={aiSummary.models.image.configured} okLabel="Configured" badLabel="Not configured" />
                </li>
                <li className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2">
                  <span className="shrink-0 text-xs text-slate-600">Embeddings: {aiSummary.models.embedding.model}</span>
                  <ConfigStatus ok={aiSummary.models.embedding.installed} okLabel="Installed" badLabel="Not installed" />
                </li>
              </ul>
            </div>
          </div>
        ) : null}
      </section>
    </div>
  )
}

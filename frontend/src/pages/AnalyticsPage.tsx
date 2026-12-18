import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  BarChart3,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  Download,
  FileSpreadsheet,
  FileText,
  MapPin,
  RefreshCw,
  Search,
  ShieldAlert,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../services/api'
import {
  downloadAnalyticsCsv,
  getComplaintsAnalytics,
  getInvestigationsAnalytics,
  getRecommendationsAnalytics,
  getRisksAnalytics,
} from '../services/intelligence'
import type {
  AnalyticsComplaintsResponse,
  AnalyticsInvestigationsResponse,
  AnalyticsRecommendationsResponse,
  AnalyticsRisksResponse,
  CsvDataset,
  IntelligenceFilterValues,
} from '../types/intelligence'
import { Loading } from '../components/Loading'
import { ErrorState } from '../components/ErrorState'
import {
  BreakdownBarChart,
  BreakdownPieChart,
  ChartCard,
  MonthlyTrendChart,
  RISK_LEVEL_COLOR_MAP,
} from '../components/intelligence/AnalyticsCharts'
import {
  EMPTY_FILTERS,
  HotspotDisclaimer,
  IntelligenceFilterBar,
  RecommendationDisclaimer,
  StatCard,
} from '../components/intelligence/IntelligenceUi'
import { formatDateTime } from '../utils/ai'

const EXPORT_DATASETS: Array<{ key: CsvDataset; label: string; description: string }> = [
  {
    key: 'complaints',
    label: 'Complaints',
    description: 'Public complaint attributes without citizen identity, description or private address.',
  },
  {
    key: 'risks',
    label: 'Risk discoveries',
    description: 'Preliminary risk discoveries with scores, coordinates and investigation status.',
  },
  {
    key: 'investigations',
    label: 'Investigations',
    description: 'Investigation statuses, priorities and final conclusions.',
  },
  {
    key: 'recommendations',
    label: 'Recommendations',
    description: 'AI recommendations with review status and priority.',
  },
  {
    key: 'hotspots',
    label: 'Preliminary hotspots',
    description: 'Spatial DBSCAN clusters of compatible risk discoveries (preliminary).',
  },
]

function BreakdownList({ title, data }: { title: string; data: Array<{ name: string; value: number; label?: string }> }) {
  if (!data || data.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 p-4 text-sm text-slate-500">
        {title}: no data for the current filters.
      </div>
    )
  }
  return (
    <div className="rounded-xl border border-slate-200 p-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</p>
      <ul className="mt-2 space-y-1.5 text-sm">
        {data.map((item) => (
          <li key={item.name} className="flex items-center justify-between gap-3">
            <span className="min-w-0 truncate text-slate-700">
              {item.label ?? item.name.replaceAll('_', ' ')}
            </span>
            <span className="shrink-0 rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-semibold text-slate-700">
              {item.value}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function AnalyticsPage({ role }: { role: 'authority' | 'admin' }) {
  const { session } = useAuth()
  const token = session?.access_token
  const [draftFilters, setDraftFilters] = useState<IntelligenceFilterValues>(EMPTY_FILTERS)
  const [appliedFilters, setAppliedFilters] = useState<IntelligenceFilterValues>(EMPTY_FILTERS)
  const [refreshKey, setRefreshKey] = useState(0)

  const [complaints, setComplaints] = useState<AnalyticsComplaintsResponse | null>(null)
  const [risks, setRisks] = useState<AnalyticsRisksResponse | null>(null)
  const [investigations, setInvestigations] = useState<AnalyticsInvestigationsResponse | null>(null)
  const [recommendations, setRecommendations] = useState<AnalyticsRecommendationsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [exportingDataset, setExportingDataset] = useState<CsvDataset | null>(null)
  const [exportMessage, setExportMessage] = useState('')
  const [exportError, setExportError] = useState('')

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    Promise.all([
      getComplaintsAnalytics(token, appliedFilters),
      getRisksAnalytics(token, appliedFilters),
      getInvestigationsAnalytics(token, appliedFilters),
      getRecommendationsAnalytics(token, appliedFilters),
    ])
      .then(([complaintsResult, risksResult, investigationsResult, recommendationsResult]) => {
        if (cancelled) return
        setComplaints(complaintsResult)
        setRisks(risksResult)
        setInvestigations(investigationsResult)
        setRecommendations(recommendationsResult)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load analytics data.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, appliedFilters, refreshKey])

  const handleExport = async (dataset: CsvDataset) => {
    if (!token) return
    setExportingDataset(dataset)
    setExportMessage('')
    setExportError('')
    try {
      const filename = await downloadAnalyticsCsv(token, dataset, appliedFilters)
      setExportMessage(`Downloaded ${filename}. Exports are based on the applied filters.`)
    } catch (requestError: unknown) {
      setExportError(getErrorMessage(requestError, 'Could not export the selected dataset.'))
    } finally {
      setExportingDataset(null)
    }
  }

  const applyFilters = () => {
    setAppliedFilters({ ...draftFilters })
  }

  const resetFilters = () => {
    setDraftFilters(EMPTY_FILTERS)
    setAppliedFilters(EMPTY_FILTERS)
  }

  const riskPath = role === 'authority' ? '/authority/risks' : '/admin/risk'
  const mapPath = role === 'authority' ? '/authority/map' : '/admin/map'
  const recommendationsPath =
    role === 'authority' ? '/authority/recommendations' : '/admin/recommendations'
  const investigationsPath =
    role === 'authority' ? '/authority/investigations' : '/admin/investigations'

  const initialLoading = loading && !complaints && !risks && !investigations && !recommendations

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">
            {role === 'admin' ? 'Admin - read only oversight' : 'Authority'}
          </p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <BarChart3 size={24} className="text-blue-600" aria-hidden="true" /> Analytics &amp;
            reports
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">
            Real database analytics for complaints, risk discoveries, investigations, preliminary
            hotspots and AI recommendations. Use the filters to narrow all charts and exports.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setRefreshKey((value) => value + 1)}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh
          </button>
        </div>
      </div>

      <IntelligenceFilterBar
        values={draftFilters}
        onChange={setDraftFilters}
        onApply={applyFilters}
        onReset={resetFilters}
        applyLabel="Apply to analytics"
        loading={loading}
      />

      <section className="rounded-2xl border border-slate-200 bg-white p-4" aria-label="CSV exports">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <FileSpreadsheet size={16} className="text-emerald-600" aria-hidden="true" /> Export
              CSV reports
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Exports use the currently applied filters and are available to approved authority
              officers and admins (read-only). Private citizen details are excluded.
            </p>
          </div>
        </div>
        <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
          {EXPORT_DATASETS.map((dataset) => (
            <div
              key={dataset.key}
              className="flex flex-col justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3"
            >
              <div>
                <p className="text-sm font-semibold text-slate-800">{dataset.label}</p>
                <p className="mt-0.5 text-xs leading-5 text-slate-500">{dataset.description}</p>
              </div>
              <button
                type="button"
                disabled={exportingDataset !== null}
                onClick={() => void handleExport(dataset.key)}
                className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 text-sm font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-60"
              >
                <Download size={15} aria-hidden="true" />
                {exportingDataset === dataset.key ? 'Preparing...' : `Export ${dataset.label}`}
              </button>
            </div>
          ))}
        </div>
        {exportMessage && (
          <p className="mt-3 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
            <CheckCircle2 size={16} aria-hidden="true" /> {exportMessage}
          </p>
        )}
        {exportError && (
          <div className="mt-3">
            <ErrorState message={exportError} />
          </div>
        )}
      </section>

      {error && <ErrorState message={error} />}

      {initialLoading ? (
        <Loading label="Loading analytics..." />
      ) : (
        <>
          {/* Complaints analytics */}
          <section className="space-y-3" aria-label="Complaint analytics">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <FileText size={20} className="text-blue-600" aria-hidden="true" /> Complaints
              </h2>
              <Link
                to={role === 'authority' ? '/authority/reports' : '/admin/reports'}
                className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Open reports
              </Link>
            </div>
            {complaints && (
              <>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <StatCard
                    label="Total complaints"
                    value={complaints.summary.total}
                    icon={FileText}
                    tone="blue"
                    hint="Matching applied filters"
                  />
                  <StatCard
                    label="Resolved"
                    value={complaints.summary.resolved}
                    icon={CheckCircle2}
                    tone="emerald"
                  />
                  <StatCard
                    label="Under review"
                    value={complaints.summary.under_review}
                    icon={Search}
                    tone="amber"
                  />
                  <StatCard
                    label="High or critical severity"
                    value={complaints.summary.high_or_critical}
                    icon={AlertTriangle}
                    tone="red"
                  />
                </div>
                <div className="grid gap-4 lg:grid-cols-2">
                  <ChartCard
                    title="Complaints by category"
                    description="Counts across canonical complaint categories."
                  >
                    <BreakdownBarChart data={complaints.by_category} horizontal />
                  </ChartCard>
                  <ChartCard
                    title="Complaints by severity"
                    description="Low, medium, high and critical severity distribution."
                  >
                    <BreakdownPieChart
                      data={complaints.by_severity}
                      colorFor={(name) => RISK_LEVEL_COLOR_MAP[name] ?? '#64748b'}
                    />
                  </ChartCard>
                  <ChartCard title="Complaints by status" description="Workflow status breakdown.">
                    <BreakdownBarChart data={complaints.by_status} />
                  </ChartCard>
                  <ChartCard
                    title="Monthly complaint trends"
                    description="Complaints created per month (UTC)."
                  >
                    <MonthlyTrendChart data={complaints.monthly_trends} color="#2563eb" />
                  </ChartCard>
                </div>
              </>
            )}
          </section>

          {/* Risk discovery analytics */}
          <section className="space-y-3" aria-label="Risk discovery analytics">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <ShieldAlert size={20} className="text-orange-600" aria-hidden="true" /> Risk
                discoveries &amp; hotspots
              </h2>
              <div className="flex flex-wrap gap-2">
                <Link
                  to={riskPath}
                  className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Open risk discoveries
                </Link>
                <Link
                  to={mapPath}
                  className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <MapPin size={14} aria-hidden="true" /> Open risk map
                </Link>
              </div>
            </div>
            {risks && (
              <>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  <StatCard
                    label="Risk discoveries"
                    value={risks.summary.total}
                    icon={ShieldAlert}
                    tone="orange"
                    hint="Dismissed discoveries excluded"
                  />
                  <StatCard
                    label="High risk"
                    value={risks.summary.high_risk}
                    icon={AlertTriangle}
                    tone="orange"
                  />
                  <StatCard
                    label="Critical risk"
                    value={risks.summary.critical_risk}
                    icon={AlertTriangle}
                    tone="red"
                  />
                  <StatCard
                    label="Authority verified"
                    value={risks.summary.authority_verified}
                    icon={CheckCircle2}
                    tone="emerald"
                  />
                  <StatCard
                    label="Preliminary hotspots"
                    value={risks.summary.hotspot_count}
                    icon={MapPin}
                    tone="amber"
                    hint="DBSCAN spatial clusters - not officially confirmed"
                  />
                  <StatCard
                    label="Supporting complaint links"
                    value={risks.summary.supporting_complaints}
                    icon={FileText}
                    tone="blue"
                  />
                </div>
                <div className="grid gap-4 lg:grid-cols-2">
                  <ChartCard
                    title="Risk level distribution"
                    description="Discovery risk levels (green low - red critical)."
                  >
                    <BreakdownPieChart
                      data={risks.by_risk_level}
                      colorFor={(name) => RISK_LEVEL_COLOR_MAP[name] ?? '#64748b'}
                    />
                  </ChartCard>
                  <ChartCard
                    title="Discoveries over time"
                    description="Discoveries created per month with average risk score."
                  >
                    <MonthlyTrendChart
                      data={risks.over_time}
                      color="#ea580c"
                      secondary={{ dataKey: 'avg_score', name: 'Avg risk score', color: '#7c3aed' }}
                    />
                  </ChartCard>
                  <ChartCard
                    title="Discoveries by category"
                    description="Preliminary AI risk categories."
                  >
                    <BreakdownBarChart data={risks.by_category} horizontal />
                  </ChartCard>
                  <ChartCard
                    title="Discoveries by status"
                    description="Authority review and investigation workflow status."
                  >
                    <BreakdownBarChart data={risks.by_status} horizontal />
                  </ChartCard>
                </div>
                <ChartCard
                  title="Preliminary hotspot distribution"
                  description="Compatible risk discoveries clustered by geographic proximity (DBSCAN)."
                >
                  <HotspotDisclaimer text={risks.hotspot_disclaimer} className="mb-3" />
                  {risks.hotspot_distribution.length === 0 ? (
                    <div className="flex h-32 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 text-center text-sm text-slate-500">
                      No preliminary hotspots detected for the current filters.
                    </div>
                  ) : (
                    <>
                      <BreakdownBarChart
                        data={risks.hotspot_distribution.map((item) => ({
                          name: item.name,
                          value: item.value,
                        }))}
                        colorFor={(_, index) => ['#f59e0b', '#ea580c', '#dc2626', '#7c3aed'][index % 4] ?? '#f59e0b'}
                        horizontal
                      />
                      <ul className="mt-3 grid gap-2 sm:grid-cols-2">
                        {risks.hotspot_distribution.map((item) => (
                          <li
                            key={item.hotspot_id}
                            className="rounded-xl border border-amber-200 bg-amber-50/60 p-3 text-xs text-amber-950"
                          >
                            <p className="font-semibold text-amber-950">{item.name}</p>
                            <p className="mt-1">
                              {item.value} discover{item.value === 1 ? 'y' : 'ies'} |{' '}
                              {item.preliminary_risk_level} risk (preliminary score{' '}
                              {item.preliminary_risk_score}/100)
                            </p>
                            <p className="mt-1">
                              {item.dominant_categories.join(', ') || 'Uncategorised'} |{' '}
                              {item.latitude.toFixed(4)}, {item.longitude.toFixed(4)}
                            </p>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                </ChartCard>
              </>
            )}
          </section>

          {/* Investigations analytics */}
          <section className="space-y-3" aria-label="Investigation analytics">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Search size={20} className="text-indigo-600" aria-hidden="true" /> Investigations
              </h2>
              <Link
                to={investigationsPath}
                className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Open investigations
              </Link>
            </div>
            {investigations && (
              <>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  <StatCard
                    label="Total investigations"
                    value={investigations.summary.total}
                    icon={Search}
                    tone="blue"
                  />
                  <StatCard
                    label="Pending review"
                    value={investigations.summary.pending_review}
                    icon={ClipboardCheck}
                    tone="amber"
                  />
                  <StatCard
                    label="Active"
                    value={investigations.summary.active}
                    icon={RefreshCw}
                    tone="blue"
                    hint="Approved, in progress or awaiting evidence"
                  />
                  <StatCard
                    label="Completed"
                    value={investigations.summary.completed}
                    icon={CheckCircle2}
                    tone="emerald"
                  />
                  <StatCard
                    label="Completed with conclusion"
                    value={investigations.summary.completed_with_conclusion}
                    icon={FileText}
                    tone="teal"
                  />
                  <StatCard
                    label="Rejected"
                    value={investigations.summary.rejected}
                    icon={AlertTriangle}
                    tone="red"
                  />
                </div>
                <div className="grid gap-4 lg:grid-cols-2">
                  <ChartCard
                    title="Investigation status distribution"
                    description="Workflow status of investigations."
                  >
                    <BreakdownBarChart data={investigations.by_status} />
                  </ChartCard>
                  <ChartCard
                    title="Investigations by priority"
                    description="Priority distribution."
                  >
                    <BreakdownPieChart
                      data={investigations.by_priority}
                      colorFor={(name) => RISK_LEVEL_COLOR_MAP[name] ?? '#64748b'}
                    />
                  </ChartCard>
                  <ChartCard
                    title="Investigations by risk category"
                    description="Category of the linked risk discovery."
                  >
                    <BreakdownBarChart data={investigations.by_category} horizontal />
                  </ChartCard>
                  <ChartCard
                    title="Investigations over time"
                    description="Investigations created per month (UTC)."
                  >
                    <MonthlyTrendChart data={investigations.over_time} color="#4f46e5" />
                  </ChartCard>
                </div>
              </>
            )}
          </section>

          {/* Recommendations analytics */}
          <section className="space-y-3" aria-label="Recommendation analytics">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                <Bot size={20} className="text-violet-600" aria-hidden="true" /> AI recommendations
              </h2>
              <Link
                to={recommendationsPath}
                className="inline-flex min-h-10 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Open recommendations
              </Link>
            </div>
            {recommendations && (
              <>
                <RecommendationDisclaimer />
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  <StatCard
                    label="Total recommendations"
                    value={recommendations.summary.total}
                    icon={ClipboardCheck}
                    tone="violet"
                  />
                  <StatCard
                    label="Pending review"
                    value={recommendations.summary.pending_review}
                    icon={ClipboardCheck}
                    tone="amber"
                    hint="Never auto-approved"
                  />
                  <StatCard
                    label="Approved"
                    value={recommendations.summary.approved}
                    icon={CheckCircle2}
                    tone="emerald"
                  />
                  <StatCard
                    label="In progress"
                    value={recommendations.summary.in_progress}
                    icon={RefreshCw}
                    tone="blue"
                  />
                  <StatCard
                    label="Completed"
                    value={recommendations.summary.completed}
                    icon={CheckCircle2}
                    tone="teal"
                  />
                  <StatCard
                    label="Rejected"
                    value={recommendations.summary.rejected}
                    icon={AlertTriangle}
                    tone="red"
                  />
                </div>
                <div className="grid gap-4 lg:grid-cols-2">
                  <ChartCard
                    title="Recommendations by status"
                    description="Authority review workflow status."
                  >
                    <BreakdownBarChart data={recommendations.by_status} />
                  </ChartCard>
                  <ChartCard
                    title="Recommendations by priority"
                    description="Suggested priority distribution."
                  >
                    <BreakdownPieChart
                      data={recommendations.by_priority}
                      colorFor={(name) => RISK_LEVEL_COLOR_MAP[name] ?? '#64748b'}
                    />
                  </ChartCard>
                  <ChartCard
                    title="Recommendations by risk category"
                    description="Category of the linked risk discovery."
                  >
                    <BreakdownBarChart data={recommendations.by_category} horizontal />
                  </ChartCard>
                  <ChartCard
                    title="Recommendations over time"
                    description="Recommendations generated per month (UTC)."
                  >
                    <MonthlyTrendChart data={recommendations.over_time} color="#7c3aed" />
                  </ChartCard>
                </div>
              </>
            )}
          </section>

          <section className="rounded-2xl border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-bold text-slate-900">Summary breakdowns</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Compact text breakdowns for quick verification and accessible reporting.
            </p>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {complaints && <BreakdownList title="Complaints by category" data={complaints.by_category} />}
              {risks && <BreakdownList title="Risks by category" data={risks.by_category} />}
              {investigations && (
                <BreakdownList title="Investigations by status" data={investigations.by_status} />
              )}
              {recommendations && (
                <BreakdownList title="Recommendations by status" data={recommendations.by_status} />
              )}
            </div>
          </section>

          <p className="text-xs text-slate-500">
            Last refreshed {formatDateTime(complaints?.generated_at)}. All figures are computed from
            stored database records matching the applied filters.
          </p>
        </>
      )}
    </div>
  )
}

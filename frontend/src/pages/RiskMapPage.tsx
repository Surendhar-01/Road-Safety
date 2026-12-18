import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowUpRight,
  ClipboardList,
  Layers,
  MapPin,
  RefreshCw,
  Search,
  ShieldAlert,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../services/api'
import { getHotspots, getRiskMap } from '../services/intelligence'
import type {
  Hotspot,
  HotspotsResponse,
  IntelligenceFilterValues,
  MarkerType,
  RiskMapMarker,
  RiskMapResponse,
} from '../types/intelligence'
import { Loading } from '../components/Loading'
import { ErrorState } from '../components/ErrorState'
import { EmptyState } from '../components/EmptyState'
import { RiskLevelBadge } from '../components/ai/AiUi'
import {
  DiscoveryStatusBadge,
  InvestigationStatusBadge,
  PriorityBadge,
} from '../components/risks/RiskUi'
import {
  EMPTY_FILTERS,
  HotspotDisclaimer,
  IntelligenceFilterBar,
  MARKER_TYPE_LABELS,
  formatLatLng,
} from '../components/intelligence/IntelligenceUi'
import { RiskMapCanvas } from '../components/intelligence/RiskMapCanvas'
import { formatDateTime, formatPercent } from '../utils/ai'

const LAYER_ORDER: MarkerType[] = [
  'risk_discovery',
  'complaint',
  'investigation',
  'hotspot',
  'evidence_needed',
]

const DEFAULT_VISIBLE_LAYERS: Record<MarkerType, boolean> = {
  risk_discovery: true,
  complaint: true,
  investigation: true,
  hotspot: true,
  evidence_needed: true,
}

const RADIUS_OPTIONS = [250, 500, 750, 1000, 1500, 2500]
const MIN_SAMPLE_OPTIONS = [2, 3, 4, 5]

const RISK_DOT_CLASS: Record<string, string> = {
  low: 'bg-green-500',
  medium: 'bg-yellow-500',
  high: 'bg-orange-500',
  critical: 'bg-red-600',
}

function MarkerDetailPanel({
  marker,
  role,
  onClose,
}: {
  marker: RiskMapMarker
  role: 'authority' | 'admin'
  onClose: () => void
}) {
  const riskPath = role === 'authority' ? '/authority/risks' : '/admin/risk'
  const investigationsPath =
    role === 'authority' ? '/authority/investigations' : '/admin/investigations'
  const reportsPath = role === 'authority' ? '/authority/reports' : '/admin/reports'
  const level = String(marker.risk_level || marker.severity || marker.priority || '').toLowerCase()
  const detailLinks: Array<{ label: string; to: string }> = []
  const addLink = (label: string, to: string | null) => {
    if (!to) return
    if (detailLinks.some((link) => link.to === to)) return
    detailLinks.push({ label, to })
  }
  if (marker.risk_discovery_id) {
    addLink('Open risk discovery detail', `${riskPath}?focus=${marker.risk_discovery_id}`)
  }
  if (marker.investigation_id) {
    addLink('Open investigation detail', `${investigationsPath}?focus=${marker.investigation_id}`)
  }
  if (marker.complaint_id) {
    addLink('Open complaint detail', `${reportsPath}/${marker.complaint_id}`)
  }

  return (
    <aside
      className="rounded-2xl border border-blue-200 bg-white p-4 sm:p-5"
      aria-label="Selected map marker details"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wide text-blue-700">
            {MARKER_TYPE_LABELS[marker.marker_type] ?? marker.marker_type}
          </p>
          <h2 className="mt-1 text-lg font-bold text-slate-950">
            {marker.title || 'Map marker'}
          </h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="min-h-11 rounded-xl border border-slate-200 px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
        >
          Close
        </button>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {level && <RiskLevelBadge level={level as 'low' | 'medium' | 'high' | 'critical'} showPreliminary={false} />}
        {marker.risk_score != null && (
          <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-700">
            Score {marker.risk_score}/100
          </span>
        )}
        {marker.marker_type === 'risk_discovery' && marker.discovery_status && (
          <DiscoveryStatusBadge status={marker.discovery_status} />
        )}
        {marker.investigation_status && (
          <InvestigationStatusBadge status={marker.investigation_status} />
        )}
        {marker.marker_type === 'complaint' && marker.status && (
          <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600 capitalize">
            Complaint: {marker.status.replaceAll('_', ' ')}
          </span>
        )}
        {marker.marker_type === 'evidence_needed' && marker.subtype && (
          <span className="rounded-full border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-800">
            {marker.subtype === 'evidence_request'
              ? 'Open evidence request'
              : marker.subtype === 'information_gap'
                ? 'Information gap'
                : 'Investigation awaiting evidence'}
          </span>
        )}
        {marker.risk_level && marker.marker_type === 'hotspot' && (
          <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800">
            Preliminary - not officially confirmed
          </span>
        )}
      </div>

      <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
        <div>
          <dt className="text-xs text-slate-500">Category</dt>
          <dd className="mt-0.5 font-medium text-slate-800">
            {marker.risk_category || marker.category || '-'}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Location</dt>
          <dd className="mt-0.5 font-medium text-slate-800">
            {marker.location_label || marker.road_name || marker.geographic_area || '-'}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Coordinates</dt>
          <dd className="mt-0.5 font-medium text-slate-800">
            {formatLatLng(marker.latitude, marker.longitude)}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Supporting complaints</dt>
          <dd className="mt-0.5 font-medium text-slate-800">
            {marker.supporting_complaint_count != null
              ? marker.supporting_complaint_count
              : marker.marker_type === 'hotspot'
                ? marker.supporting_complaint_count ?? 0
                : '-'}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Investigation status</dt>
          <dd className="mt-0.5 font-medium text-slate-800">
            {marker.investigation_status_label ||
              marker.investigation_status ||
              marker.request_status ||
              'Not proposed'}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-slate-500">Last updated</dt>
          <dd className="mt-0.5 font-medium text-slate-800">
            {formatDateTime(marker.updated_at || marker.last_updated || marker.created_at)}
          </dd>
        </div>
        {marker.marker_type === 'hotspot' && (
          <>
            <div>
              <dt className="text-xs text-slate-500">Related discoveries</dt>
              <dd className="mt-0.5 font-medium text-slate-800">
                {marker.risk_discovery_count ?? 0}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Dominant categories</dt>
              <dd className="mt-0.5 font-medium text-slate-800">
                {(marker.dominant_categories ?? []).join(', ') || '-'}
              </dd>
            </div>
          </>
        )}
        {marker.risk_discovery_id && marker.marker_type === 'risk_discovery' && (
          <div>
            <dt className="text-xs text-slate-500">Requires more evidence</dt>
            <dd className="mt-0.5 font-medium text-slate-800">
              {marker.requires_more_evidence ? 'Yes - follow-up needed' : 'No'}
            </dd>
          </div>
        )}
        {marker.expires_at && (
          <div>
            <dt className="text-xs text-slate-500">Evidence request expires</dt>
            <dd className="mt-0.5 font-medium text-slate-800">{formatDateTime(marker.expires_at)}</dd>
          </div>
        )}
        {marker.assigned_authority_name && (
          <div>
            <dt className="text-xs text-slate-500">Assigned authority</dt>
            <dd className="mt-0.5 font-medium text-slate-800">{marker.assigned_authority_name}</dd>
          </div>
        )}
      </dl>

      {marker.description && (
        <p className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm leading-6 text-slate-700">
          {marker.description}
        </p>
      )}
      {marker.explanation && (
        <p className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs leading-5 text-amber-900">
          {marker.explanation}
        </p>
      )}
      {marker.investigation_status && marker.marker_type !== 'investigation' && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
          <span>Investigation status:</span>
          <InvestigationStatusBadge status={marker.investigation_status} />
        </div>
      )}
      {!marker.investigation_status && marker.priority && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
          <span>Priority:</span>
          <PriorityBadge priority={marker.priority} />
        </div>
      )}

      {detailLinks.length > 0 && (
        <div className="mt-4 flex flex-wrap gap-2">
          {detailLinks.map((link) => (
            <Link
              key={link.to}
              to={link.to}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-blue-200 bg-blue-50 px-3 text-sm font-semibold text-blue-800 hover:bg-blue-100"
            >
              {link.label} <ArrowUpRight size={15} aria-hidden="true" />
            </Link>
          ))}
        </div>
      )}
    </aside>
  )
}

function HotspotCard({
  hotspot,
  role,
}: {
  hotspot: Hotspot
  role: 'authority' | 'admin'
}) {
  const riskPath = role === 'authority' ? '/authority/risks' : '/admin/risk'
  const investigationsPath =
    role === 'authority' ? '/authority/investigations' : '/admin/investigations'
  return (
    <article className="rounded-2xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wide text-amber-700">
            Preliminary hotspot - not officially confirmed
          </p>
          <h3 className="mt-1 font-bold text-slate-950">{hotspot.title}</h3>
          <p className="mt-1 flex items-center gap-1 text-xs text-slate-500">
            <MapPin size={13} aria-hidden="true" /> {hotspot.geographic_area} (
            {formatLatLng(hotspot.latitude, hotspot.longitude)})
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <RiskLevelBadge level={hotspot.preliminary_risk_level} showPreliminary={false} />
          <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-700">
            Preliminary score {hotspot.preliminary_risk_score}/100
          </span>
        </div>
      </div>

      <div className="mt-3 grid gap-2 text-xs text-slate-600 sm:grid-cols-2 lg:grid-cols-4">
        <p>
          <span className="text-slate-500">Related discoveries: </span>
          <strong className="text-slate-800">{hotspot.risk_discovery_count}</strong>
        </p>
        <p>
          <span className="text-slate-500">Supporting complaints: </span>
          <strong className="text-slate-800">{hotspot.supporting_complaint_count}</strong>
        </p>
        <p>
          <span className="text-slate-500">Completed investigations: </span>
          <strong className="text-slate-800">{hotspot.completed_investigation_count}</strong>
        </p>
        <p>
          <span className="text-slate-500">Confidence: </span>
          <strong className="text-slate-800">{formatPercent(hotspot.confidence)}</strong>
        </p>
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {hotspot.dominant_categories.map((category) => (
          <span
            key={category}
            className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700"
          >
            {category}
          </span>
        ))}
        <span className="rounded-full border border-violet-200 bg-violet-50 px-2.5 py-1 text-xs text-violet-800">
          {hotspot.compatibility_group_label}
        </span>
        <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
          Radius {hotspot.radius_meters} m
        </span>
      </div>

      <p className="mt-3 text-sm leading-6 text-slate-700">{hotspot.explanation}</p>

      <details className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
        <summary className="cursor-pointer text-sm font-semibold text-slate-800">
          Supporting evidence ({hotspot.supporting_evidence.length}) and investigation findings (
          {hotspot.investigation_findings.length})
        </summary>
        <ul className="mt-3 space-y-2">
          {hotspot.supporting_evidence.map((item) => (
            <li key={item.discovery_id} className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <Link
                  to={`${riskPath}?focus=${item.discovery_id}`}
                  className="font-semibold text-blue-700 hover:underline"
                >
                  {item.title || 'Risk discovery'}
                </Link>
                <RiskLevelBadge
                  level={(item.risk_level ?? 'low') as 'low' | 'medium' | 'high' | 'critical'}
                  showPreliminary={false}
                />
              </div>
              <p className="mt-1 text-slate-600">
                {item.risk_category || 'Uncategorised'} | score {item.risk_score ?? '-'}/100 |
                location {item.location_label || '-'} | {item.supporting_complaint_count} supporting
                complaint{item.supporting_complaint_count === 1 ? '' : 's'}
              </p>
              <div className="mt-1 flex flex-wrap items-center gap-2">
                {item.discovery_status && <DiscoveryStatusBadge status={item.discovery_status} />}
                {item.investigation_status && (
                  <InvestigationStatusBadge status={item.investigation_status} />
                )}
                {item.has_authority_conclusion && (
                  <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-xs font-semibold text-emerald-700">
                    Authority conclusion recorded
                  </span>
                )}
              </div>
            </li>
          ))}
        </ul>
        {hotspot.investigation_findings.length > 0 && (
          <div className="mt-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Investigation findings
            </p>
            <ul className="mt-2 space-y-2">
              {hotspot.investigation_findings.map((finding) => (
                <li
                  key={`${finding.discovery_id}-${finding.investigation_id ?? 'none'}`}
                  className="rounded-lg border border-slate-200 bg-white p-3 text-xs"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <InvestigationStatusBadge status={finding.investigation_status} />
                    {finding.priority && <PriorityBadge priority={finding.priority} />}
                    {finding.investigation_id && (
                      <Link
                        to={`${investigationsPath}?focus=${finding.investigation_id}`}
                        className="font-semibold text-blue-700 hover:underline"
                      >
                        Open investigation
                      </Link>
                    )}
                  </div>
                  <p className="mt-1 text-slate-600">
                    {finding.conclusion
                      ? `Conclusion: ${finding.conclusion}`
                      : 'No authority conclusion recorded yet.'}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        )}
      </details>
    </article>
  )
}

export function RiskMapPage({ role }: { role: 'authority' | 'admin' }) {
  const { session } = useAuth()
  const token = session?.access_token
  const [draftFilters, setDraftFilters] = useState<IntelligenceFilterValues>(EMPTY_FILTERS)
  const [appliedFilters, setAppliedFilters] = useState<IntelligenceFilterValues>(EMPTY_FILTERS)
  const [data, setData] = useState<RiskMapResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [visibleLayers, setVisibleLayers] = useState<Record<MarkerType, boolean>>(
    DEFAULT_VISIBLE_LAYERS,
  )
  const [selectedMarker, setSelectedMarker] = useState<RiskMapMarker | null>(null)
  const detailRef = useRef<HTMLDivElement>(null)

  const [radiusMeters, setRadiusMeters] = useState(750)
  const [minSamples, setMinSamples] = useState(2)
  const [hotspots, setHotspots] = useState<HotspotsResponse | null>(null)
  const [hotspotLoading, setHotspotLoading] = useState(true)
  const [hotspotError, setHotspotError] = useState('')
  const [hotspotRefreshKey, setHotspotRefreshKey] = useState(0)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    getRiskMap(token, appliedFilters)
      .then((result) => {
        if (cancelled) return
        setData(result)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load the interactive risk map.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, appliedFilters, refreshKey])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setHotspotLoading(true)
    getHotspots(token, {
      ...appliedFilters,
      radius_meters: radiusMeters,
      min_samples: minSamples,
    })
      .then((result) => {
        if (cancelled) return
        setHotspots(result)
        setHotspotError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setHotspotError(getErrorMessage(requestError, 'Could not run hotspot analysis.'))
      })
      .finally(() => {
        if (!cancelled) setHotspotLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, appliedFilters, radiusMeters, minSamples, hotspotRefreshKey])

  const visibleMarkers = useMemo(
    () => (data?.markers ?? []).filter((marker) => visibleLayers[marker.marker_type]),
    [data, visibleLayers],
  )

  const layerCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const layer of data?.layers ?? []) counts[layer.key] = layer.count
    return counts
  }, [data])

  const applyFilters = () => {
    setAppliedFilters({ ...draftFilters })
    setSelectedMarker(null)
  }

  const resetFilters = () => {
    setDraftFilters(EMPTY_FILTERS)
    setAppliedFilters(EMPTY_FILTERS)
    setSelectedMarker(null)
  }

  const toggleLayer = (key: MarkerType) => {
    setVisibleLayers((current) => ({ ...current, [key]: !current[key] }))
  }

  const openMarkerDetails = (marker: RiskMapMarker) => {
    setSelectedMarker(marker)
    window.setTimeout(() => {
      detailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    }, 50)
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">{role === 'admin' ? 'Admin - read only' : 'Authority'}</p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <MapPin size={24} className="text-blue-600" aria-hidden="true" /> Interactive road risk map
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">
            Risk discoveries, complaint locations, investigation locations, preliminary hotspots and
            locations needing additional evidence using real stored coordinates.
          </p>
        </div>
        <button
          type="button"
          onClick={() => setRefreshKey((value) => value + 1)}
          className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
        >
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
          Refresh
        </button>
      </div>

      <IntelligenceFilterBar
        values={draftFilters}
        onChange={setDraftFilters}
        onApply={applyFilters}
        onReset={resetFilters}
        applyLabel="Apply to map"
        loading={loading}
      />

      {error && <ErrorState message={error} />}
      {data?.privacy_note && (
        <p className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-xs leading-5 text-blue-900">
          {data.privacy_note}
        </p>
      )}

      {loading && !data ? (
        <Loading label="Loading road risk map..." />
      ) : (
        <>
          <section className="rounded-2xl border border-slate-200 bg-white p-4" aria-label="Map layers">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <Layers size={16} className="text-blue-600" aria-hidden="true" /> Map layers and
                marker counts
              </h2>
              <RiskMapLegend />
            </div>
            <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
              {LAYER_ORDER.map((key) => (
                <label
                  key={key}
                  className="flex min-h-11 cursor-pointer items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700"
                >
                  <span className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={visibleLayers[key]}
                      onChange={() => toggleLayer(key)}
                      className="h-4 w-4 accent-blue-600"
                    />
                    {MARKER_TYPE_LABELS[key]}
                  </span>
                  <span className="rounded-full border border-slate-200 bg-white px-2 text-xs font-semibold text-slate-700">
                    {layerCounts[key] ?? 0}
                  </span>
                </label>
              ))}
            </div>
            <p className="mt-2 text-xs text-slate-500">
              Showing {visibleMarkers.length} of {data?.counts.total ?? 0} markers. Click a marker or
              cluster to inspect details. Data generated {formatDateTime(data?.generated_at)}.
            </p>
          </section>

          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
            <div className="min-w-0">
              {visibleMarkers.length === 0 ? (
                <EmptyState
                  icon={MapPin}
                  title="No map markers for the current filters"
                  description="Adjust the date range, location, category, severity or investigation status filters, or enable more map layers."
                />
              ) : (
                <RiskMapCanvas
                  markers={visibleMarkers}
                  onSelect={setSelectedMarker}
                  onOpenDetails={openMarkerDetails}
                />
              )}
            </div>
            <div ref={detailRef} className="min-w-0">
              {selectedMarker ? (
                <MarkerDetailPanel
                  marker={selectedMarker}
                  role={role}
                  onClose={() => setSelectedMarker(null)}
                />
              ) : (
                <aside className="rounded-2xl border border-dashed border-slate-300 bg-white p-5 text-sm text-slate-500">
                  <Search size={20} className="text-slate-400" aria-hidden="true" />
                  <h2 className="mt-2 font-semibold text-slate-800">Marker details</h2>
                  <p className="mt-1 leading-6">
                    Select a marker or cluster on the map to view its title, category, risk score,
                    location, supporting complaints, investigation status, last updated time and
                    detail navigation.
                  </p>
                </aside>
              )}
            </div>
          </div>

          <section
            id="hotspots-panel"
            className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5"
            aria-label="Geographic hotspot analysis"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="flex items-center gap-2 text-lg font-bold text-slate-950">
                  <ShieldAlert size={20} className="text-amber-600" aria-hidden="true" /> Geographic
                  hotspot analysis
                </h2>
                <p className="mt-1 max-w-3xl text-xs text-slate-500">
                  Spatial clustering (DBSCAN) of risk discoveries within compatible risk-category
                  families only. Nearby risks from unrelated categories are never combined.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setHotspotRefreshKey((value) => value + 1)}
                className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
              >
                <RefreshCw
                  size={15}
                  className={hotspotLoading ? 'animate-spin' : ''}
                  aria-hidden="true"
                />
                Re-run analysis
              </button>
            </div>

            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <label className="block text-xs font-medium text-slate-600">
                Cluster radius
                <select
                  value={radiusMeters}
                  onChange={(event) => setRadiusMeters(Number(event.target.value))}
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
                >
                  {RADIUS_OPTIONS.map((radius) => (
                    <option key={radius} value={radius}>
                      {radius} metres
                    </option>
                  ))}
                </select>
              </label>
              <label className="block text-xs font-medium text-slate-600">
                Minimum discoveries per hotspot
                <select
                  value={minSamples}
                  onChange={(event) => setMinSamples(Number(event.target.value))}
                  className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm text-slate-800"
                >
                  {MIN_SAMPLE_OPTIONS.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs text-slate-500">Preliminary hotspots found</p>
                <p className="mt-1 text-2xl font-bold text-slate-950">
                  {hotspots?.count ?? 0}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs text-slate-500">Analysis parameters</p>
                <p className="mt-1 text-sm font-semibold text-slate-800">
                  {hotspots?.radius_meters ?? radiusMeters} m radius | min{' '}
                  {hotspots?.min_samples ?? minSamples} discoveries
                </p>
              </div>
            </div>

            <HotspotDisclaimer
              text={hotspots?.disclaimer || data?.hotspot_disclaimer}
              className="mt-3"
            />
            {hotspotError && (
              <div className="mt-3">
                <ErrorState message={hotspotError} />
              </div>
            )}
            {hotspotLoading && !hotspots ? (
              <p className="mt-4 text-sm text-slate-500" role="status">
                Running geographic hotspot analysis...
              </p>
            ) : (hotspots?.hotspots?.length ?? 0) === 0 ? (
              <div className="mt-4">
                <EmptyState
                  icon={AlertTriangle}
                  title="No preliminary hotspots detected"
                  description="Hotspots require at least the minimum number of compatible risk discoveries with real coordinates within the selected radius and filters."
                />
              </div>
            ) : (
              <div className="mt-4 grid gap-4 xl:grid-cols-2">
                {hotspots?.hotspots.map((hotspot) => (
                  <HotspotCard key={hotspot.id} hotspot={hotspot} role={role} />
                ))}
              </div>
            )}
          </section>

          <div className="flex flex-wrap gap-2">
            <Link
              to={role === 'authority' ? '/authority/recommendations' : '/admin/analytics'}
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <ClipboardList size={15} aria-hidden="true" />
              {role === 'authority' ? 'Open recommendations' : 'Open analytics & reports'}
            </Link>
            <Link
              to={
                role === 'authority'
                  ? '/authority/investigations'
                  : `/admin/investigations`
              }
              className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Search size={15} aria-hidden="true" /> Open investigations
            </Link>
          </div>
        </>
      )}
    </div>
  )
}

function RiskMapLegend() {
  return (
    <ul className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
      {[
        ['low', 'Low'],
        ['medium', 'Medium'],
        ['high', 'High'],
        ['critical', 'Critical'],
      ].map(([level, label]) => (
        <li key={level} className="inline-flex items-center gap-1.5">
          <span
            className={`h-2.5 w-2.5 rounded-full ${RISK_DOT_CLASS[level] ?? 'bg-slate-400'}`}
            aria-hidden="true"
          />
          {label}
        </li>
      ))}
      <li className="inline-flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rotate-45 border border-slate-400 bg-slate-300" aria-hidden="true" />
        Evidence needed
      </li>
    </ul>
  )
}

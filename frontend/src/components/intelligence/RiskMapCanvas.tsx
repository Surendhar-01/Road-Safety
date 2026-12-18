import { useEffect, useMemo, useRef } from 'react'
import { MapContainer, TileLayer, useMap } from 'react-leaflet'
import L from 'leaflet'
import { MarkerClusterGroup } from 'leaflet.markercluster'
import type { MarkerCluster } from 'leaflet.markercluster'
import 'leaflet/dist/leaflet.css'
import type { RiskMapMarker } from '../../types/intelligence'
import { MARKER_TYPE_LABELS, formatLatLng } from './IntelligenceUi'

const DEFAULT_CENTER: [number, number] = [20.5937, 78.9629]
const DEFAULT_ZOOM = 5

const RISK_COLORS: Record<string, string> = {
  low: '#16a34a',
  medium: '#eab308',
  high: '#ea580c',
  critical: '#dc2626',
}

const RISK_RANK: Record<string, number> = {
  low: 1,
  medium: 2,
  high: 3,
  critical: 4,
}

function markerColor(marker: RiskMapMarker): string {
  const level = String(marker.risk_level || 'medium').toLowerCase()
  return RISK_COLORS[level] ?? '#64748b'
}

function markerLevel(marker: RiskMapMarker): string {
  const level = String(marker.risk_level || 'medium').toLowerCase()
  if (level in RISK_RANK) return level
  if (marker.marker_type === 'complaint') return String(marker.severity || 'medium').toLowerCase()
  return 'medium'
}

function markerIcon(marker: RiskMapMarker): L.DivIcon {
  const color = markerColor(marker)
  if (marker.marker_type === 'hotspot') {
    return L.divIcon({
      className: 'roadsage-map-marker',
      html: `<div style="width:28px;height:28px;border-radius:9999px;border:3px solid ${color};background:${color}33;box-shadow:0 0 0 4px ${color}22,0 2px 6px rgba(15,23,42,0.35);display:flex;align-items:center;justify-content:center;"><span style="width:9px;height:9px;border-radius:9999px;background:${color};display:block;"></span></div>`,
      iconSize: [28, 28],
      iconAnchor: [14, 14],
      popupAnchor: [0, -12],
    })
  }
  if (marker.marker_type === 'complaint') {
    return L.divIcon({
      className: 'roadsage-map-marker',
      html: `<div style="width:14px;height:14px;border-radius:9999px;background:${color};border:2px solid #ffffff;box-shadow:0 2px 5px rgba(15,23,42,0.35);"></div>`,
      iconSize: [14, 14],
      iconAnchor: [7, 7],
      popupAnchor: [0, -8],
    })
  }
  if (marker.marker_type === 'investigation') {
    return L.divIcon({
      className: 'roadsage-map-marker',
      html: `<div style="width:18px;height:18px;border-radius:5px;background:${color};border:2px solid #ffffff;box-shadow:0 2px 5px rgba(15,23,42,0.35);"></div>`,
      iconSize: [18, 18],
      iconAnchor: [9, 9],
      popupAnchor: [0, -10],
    })
  }
  if (marker.marker_type === 'evidence_needed') {
    return L.divIcon({
      className: 'roadsage-map-marker',
      html: `<div style="width:14px;height:14px;transform:rotate(45deg);background:${color};border:2px solid #ffffff;box-shadow:0 2px 5px rgba(15,23,42,0.35);"></div>`,
      iconSize: [18, 18],
      iconAnchor: [9, 9],
      popupAnchor: [0, -10],
    })
  }
  return L.divIcon({
    className: 'roadsage-map-marker',
    html: `<div style="width:22px;height:22px;border-radius:9999px;background:${color};border:3px solid #ffffff;box-shadow:0 2px 6px rgba(15,23,42,0.4);display:flex;align-items:center;justify-content:center;"><span style="width:6px;height:6px;border-radius:9999px;background:#ffffff;display:block;"></span></div>`,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
    popupAnchor: [0, -12],
  })
}

function timeLabel(value: string | null | undefined): string | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date.toLocaleString()
}

function buildPopupContent(
  marker: RiskMapMarker,
  onOpenDetails: (marker: RiskMapMarker) => void,
): HTMLElement {
  const container = document.createElement('div')
  container.style.minWidth = '210px'
  container.style.maxWidth = '280px'

  const title = document.createElement('p')
  title.textContent = marker.title || MARKER_TYPE_LABELS[marker.marker_type] || 'Map marker'
  title.style.cssText = 'margin:0 0 4px;font-weight:700;font-size:13px;color:#0f172a;'
  container.appendChild(title)

  const type = document.createElement('span')
  type.textContent = MARKER_TYPE_LABELS[marker.marker_type] ?? marker.marker_type
  type.style.cssText =
    'display:inline-block;margin-bottom:6px;padding:2px 8px;border-radius:9999px;background:#f1f5f9;color:#334155;font-size:11px;font-weight:600;'
  container.appendChild(type)

  const addLine = (label: string, value: string | null | undefined | number) => {
    if (value == null || value === '') return
    const line = document.createElement('p')
    line.style.cssText = 'margin:2px 0;font-size:11.5px;line-height:1.5;color:#475569;'
    const strong = document.createElement('strong')
    strong.textContent = `${label}: `
    strong.style.color = '#334155'
    line.appendChild(strong)
    line.appendChild(document.createTextNode(String(value)))
    container.appendChild(line)
  }

  const category = marker.risk_category || marker.category
  addLine('Category', category)
  addLine(
    'Risk / severity',
    String(marker.risk_level || marker.severity || marker.priority || 'medium'),
  )
  addLine(
    'Score',
    marker.risk_score != null ? `${marker.risk_score}/100` : null,
  )
  addLine('Location', marker.location_label || marker.road_name || marker.geographic_area)
  if (marker.supporting_complaint_count != null) {
    addLine('Supporting complaints', marker.supporting_complaint_count)
  }
  if (marker.risk_discovery_count != null) {
    addLine('Related discoveries', marker.risk_discovery_count)
  }
  addLine(
    'Investigation status',
    marker.investigation_status_label || marker.investigation_status || marker.request_status,
  )
  addLine('Last updated', timeLabel(marker.updated_at || marker.last_updated || marker.created_at))
  if (marker.description) addLine('Details', marker.description)
  addLine('Coordinates', formatLatLng(marker.latitude, marker.longitude))

  const button = document.createElement('button')
  button.type = 'button'
  button.textContent = 'Open details'
  button.style.cssText =
    'margin-top:8px;width:100%;min-height:36px;border-radius:10px;border:0;background:#2563eb;color:#ffffff;font-size:12px;font-weight:600;cursor:pointer;'
  button.addEventListener('click', () => onOpenDetails(marker))
  container.appendChild(button)
  return container
}

function ClusterLayer({
  markers,
  onSelect,
  onOpenDetails,
}: {
  markers: RiskMapMarker[]
  onSelect: (marker: RiskMapMarker) => void
  onOpenDetails: (marker: RiskMapMarker) => void
}) {
  const map = useMap()
  const onSelectRef = useRef(onSelect)
  const onOpenDetailsRef = useRef(onOpenDetails)
  const lastBoundsSignature = useRef('')
  onSelectRef.current = onSelect
  onOpenDetailsRef.current = onOpenDetails

  useEffect(() => {
    const markerData = new Map<L.Marker, RiskMapMarker>()
    const clusterGroup = new MarkerClusterGroup({
      maxClusterRadius: 52,
      showCoverageOnHover: false,
      spiderfyOnMaxZoom: true,
      zoomToBoundsOnClick: true,
      iconCreateFunction: (cluster: MarkerCluster) => {
        const children = cluster.getAllChildMarkers() as L.Marker[]
        let highest = 'low'
        for (const child of children) {
          const data = markerData.get(child)
          if (!data) continue
          const level = markerLevel(data)
          if ((RISK_RANK[level] ?? 1) > (RISK_RANK[highest] ?? 1)) highest = level
        }
        const color = RISK_COLORS[highest] ?? '#2563eb'
        const count = cluster.getChildCount()
        return L.divIcon({
          className: 'roadsage-cluster-icon',
          html: `<div style="width:40px;height:40px;border-radius:9999px;background:${color};color:#ffffff;border:3px solid #ffffff;box-shadow:0 3px 10px rgba(15,23,42,0.35);display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:700;">${count}</div>`,
          iconSize: [40, 40],
          iconAnchor: [20, 20],
        })
      },
    })

    for (const marker of markers) {
      if (!Number.isFinite(marker.latitude) || !Number.isFinite(marker.longitude)) continue
      const leafletMarker = L.marker([marker.latitude, marker.longitude], {
        icon: markerIcon(marker),
        title: marker.title || MARKER_TYPE_LABELS[marker.marker_type] || 'Map marker',
        keyboard: true,
        zIndexOffset: marker.marker_type === 'hotspot' ? 100 : 300,
      })
      markerData.set(leafletMarker, marker)
      const popup = L.popup({ maxWidth: 300, minWidth: 220, autoPanPadding: [24, 24] }).setContent(
        buildPopupContent(marker, (selected) => onOpenDetailsRef.current(selected)),
      )
      leafletMarker.bindPopup(popup)
      leafletMarker.on('click', () => onSelectRef.current(marker))
      clusterGroup.addLayer(leafletMarker)
    }

    map.addLayer(clusterGroup as unknown as L.Layer)

    const signature = markers
      .map((marker) => `${marker.id}:${marker.latitude.toFixed(5)}:${marker.longitude.toFixed(5)}`)
      .join('|')
    if (signature && signature !== lastBoundsSignature.current) {
      lastBoundsSignature.current = signature
      const bounds = L.latLngBounds(
        markers
          .filter(
            (marker) =>
              Number.isFinite(marker.latitude) && Number.isFinite(marker.longitude),
          )
          .map((marker) => [marker.latitude, marker.longitude] as [number, number]),
      )
      if (bounds.isValid()) {
        map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 })
      }
    }

    return () => {
      map.removeLayer(clusterGroup as unknown as L.Layer)
      clusterGroup.clearLayers()
    }
  }, [map, markers])

  return null
}

export function RiskMapCanvas({
  markers,
  onSelect,
  onOpenDetails,
  heightClass = 'h-[420px] sm:h-[520px]',
}: {
  markers: RiskMapMarker[]
  onSelect: (marker: RiskMapMarker) => void
  onOpenDetails: (marker: RiskMapMarker) => void
  heightClass?: string
}) {
  const center = useMemo<[number, number]>(() => {
    const first = markers.find(
      (marker) => Number.isFinite(marker.latitude) && Number.isFinite(marker.longitude),
    )
    return first ? [first.latitude, first.longitude] : DEFAULT_CENTER
  }, [markers])

  return (
    <div
      className={`isolate relative z-0 overflow-hidden rounded-2xl border border-slate-200 bg-slate-100 ${heightClass}`}
    >
      <MapContainer
        center={center}
        zoom={markers.length > 0 ? 11 : DEFAULT_ZOOM}
        scrollWheelZoom
        style={{ height: '100%', width: '100%' }}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <ClusterLayer markers={markers} onSelect={onSelect} onOpenDetails={onOpenDetails} />
      </MapContainer>
    </div>
  )
}

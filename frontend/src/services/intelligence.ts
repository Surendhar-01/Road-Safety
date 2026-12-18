import { api } from './api'
import type {
  AdminDashboardResponse,
  AnalyticsComplaintsResponse,
  AnalyticsInvestigationsResponse,
  AnalyticsRecommendationsResponse,
  AnalyticsRisksResponse,
  AuthorityDashboardResponse,
  CsvDataset,
  HotspotsResponse,
  IntelligenceFilterValues,
  RecommendationDetailResponse,
  RecommendationEditPayload,
  RecommendationGenerateBatchResponse,
  RecommendationGenerateSingleResponse,
  RecommendationListParams,
  RecommendationListResponse,
  RecommendationMutationResponse,
  RecommendationStatusPayload,
  RiskMapResponse,
} from '../types/intelligence'

function authHeaders(token: string) {
  return { Authorization: `Bearer ${token}` }
}

function cleanFilterParams(filters: Partial<IntelligenceFilterValues>) {
  const params: Record<string, string> = {}
  for (const key of [
    'start_date',
    'end_date',
    'location',
    'category',
    'severity',
    'investigation_status',
  ] as const) {
    const value = filters[key]
    if (value && value.trim()) params[key] = value.trim()
  }
  return params
}

// ---------------------------------------------------------------------------
// Dashboards
// ---------------------------------------------------------------------------
export async function getAuthorityDashboard(token: string) {
  const response = await api.get<AuthorityDashboardResponse>('/api/v1/dashboard/authority', {
    headers: authHeaders(token),
    timeout: 30_000,
  })
  return response.data
}

export async function getAdminDashboard(token: string) {
  const response = await api.get<AdminDashboardResponse>('/api/v1/dashboard/admin', {
    headers: authHeaders(token),
    timeout: 30_000,
  })
  return response.data
}

// ---------------------------------------------------------------------------
// Interactive risk map + hotspots
// ---------------------------------------------------------------------------
export async function getRiskMap(
  token: string,
  filters: Partial<IntelligenceFilterValues> = {},
) {
  const response = await api.get<RiskMapResponse>('/api/v1/risks/map', {
    headers: authHeaders(token),
    params: cleanFilterParams(filters),
    timeout: 30_000,
  })
  return response.data
}

export interface HotspotParams extends Partial<IntelligenceFilterValues> {
  radius_meters?: number
  min_samples?: number
}

export async function getHotspots(token: string, params: HotspotParams = {}) {
  const response = await api.get<HotspotsResponse>('/api/v1/risks/hotspots', {
    headers: authHeaders(token),
    params: {
      ...cleanFilterParams(params),
      ...(params.radius_meters ? { radius_meters: params.radius_meters } : {}),
      ...(params.min_samples ? { min_samples: params.min_samples } : {}),
    },
    timeout: 30_000,
  })
  return response.data
}

// ---------------------------------------------------------------------------
// Recommendations
// ---------------------------------------------------------------------------
export async function generateRecommendations(
  token: string,
  payload: { risk_discovery_id?: string; generate_all?: boolean },
) {
  const response = await api.post<
    RecommendationGenerateSingleResponse | RecommendationGenerateBatchResponse
  >('/api/v1/recommendations/generate', payload, {
    headers: authHeaders(token),
    timeout: 120_000,
  })
  return response.data
}

export async function getRecommendations(
  token: string,
  params: RecommendationListParams = {},
) {
  const response = await api.get<RecommendationListResponse>('/api/v1/recommendations', {
    headers: authHeaders(token),
    params,
  })
  return response.data
}

export async function getRecommendation(token: string, recommendationId: string) {
  const response = await api.get<RecommendationDetailResponse>(
    `/api/v1/recommendations/${recommendationId}`,
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function updateRecommendationStatus(
  token: string,
  recommendationId: string,
  payload: RecommendationStatusPayload,
) {
  const response = await api.patch<RecommendationMutationResponse>(
    `/api/v1/recommendations/${recommendationId}/status`,
    payload,
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function editRecommendation(
  token: string,
  recommendationId: string,
  payload: RecommendationEditPayload,
) {
  const response = await api.patch<RecommendationMutationResponse>(
    `/api/v1/recommendations/${recommendationId}`,
    payload,
    { headers: authHeaders(token) },
  )
  return response.data
}

// ---------------------------------------------------------------------------
// Analytics + CSV export
// ---------------------------------------------------------------------------
export async function getComplaintsAnalytics(
  token: string,
  filters: Partial<IntelligenceFilterValues> = {},
) {
  const response = await api.get<AnalyticsComplaintsResponse>('/api/v1/analytics/complaints', {
    headers: authHeaders(token),
    params: cleanFilterParams(filters),
    timeout: 30_000,
  })
  return response.data
}

export async function getRisksAnalytics(
  token: string,
  filters: Partial<IntelligenceFilterValues> = {},
) {
  const response = await api.get<AnalyticsRisksResponse>('/api/v1/analytics/risks', {
    headers: authHeaders(token),
    params: cleanFilterParams(filters),
    timeout: 30_000,
  })
  return response.data
}

export async function getInvestigationsAnalytics(
  token: string,
  filters: Partial<IntelligenceFilterValues> = {},
) {
  const response = await api.get<AnalyticsInvestigationsResponse>('/api/v1/analytics/investigations', {
    headers: authHeaders(token),
    params: cleanFilterParams(filters),
    timeout: 30_000,
  })
  return response.data
}

export async function getRecommendationsAnalytics(
  token: string,
  filters: Partial<IntelligenceFilterValues> = {},
) {
  const response = await api.get<AnalyticsRecommendationsResponse>('/api/v1/analytics/recommendations', {
    headers: authHeaders(token),
    params: cleanFilterParams(filters),
    timeout: 30_000,
  })
  return response.data
}

function filenameFromDisposition(header: unknown): string | null {
  if (typeof header !== 'string') return null
  const match = /filename="?([^";]+)"?/i.exec(header)
  return match ? match[1] : null
}

export async function downloadAnalyticsCsv(
  token: string,
  dataset: CsvDataset,
  filters: Partial<IntelligenceFilterValues> = {},
) {
  const response = await api.get<Blob>('/api/v1/analytics/export', {
    headers: authHeaders(token),
    params: { ...cleanFilterParams(filters), dataset },
    responseType: 'blob',
    timeout: 60_000,
  })
  const blob =
    response.data instanceof Blob
      ? response.data
      : new Blob([response.data as unknown as BlobPart], { type: 'text/csv;charset=utf-8' })
  const filename =
    filenameFromDisposition(response.headers['content-disposition']) ??
    `roadsage-${dataset}-export.csv`
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1500)
  return filename
}

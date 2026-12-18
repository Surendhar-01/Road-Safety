import { api } from './api'
import type {
  EvidenceRequestCreateResponse,
  EvidenceRequestDetailResponse,
  EvidenceRequestListResponse,
  EvidenceSubmitResponse,
  InvestigationDetailResponse,
  InvestigationListResponse,
  InvestigationMonitoringResponse,
  InvestigationMutationResponse,
  RiskDetailResponse,
  RiskDiscoverResponse,
  RiskListResponse,
  SubmissionReviewResponse,
} from '../types/risks'

function authHeaders(token: string) {
  return { Authorization: `Bearer ${token}` }
}

// ---------------------------------------------------------------------------
// Risk discoveries
// ---------------------------------------------------------------------------
export interface RiskListParams {
  search?: string
  category?: string
  status?: string
  risk_level?: string
  sort?: string
  limit?: number
  offset?: number
}

export async function discoverRisk(
  token: string,
  payload: { group_id?: string; complaint_id?: string },
) {
  const response = await api.post<RiskDiscoverResponse>('/api/v1/risks/discover', payload, {
    headers: authHeaders(token),
    timeout: 90_000,
  })
  return response.data
}

export async function getRisks(token: string, params: RiskListParams = {}) {
  const response = await api.get<RiskListResponse>('/api/v1/risks', {
    headers: authHeaders(token),
    params,
  })
  return response.data
}

export async function getRisk(token: string, riskId: string) {
  const response = await api.get<RiskDetailResponse>(`/api/v1/risks/${riskId}`, {
    headers: authHeaders(token),
  })
  return response.data
}

// ---------------------------------------------------------------------------
// Investigations (authority workflow)
// ---------------------------------------------------------------------------
export interface InvestigationListParams {
  status?: string
  priority?: string
  assigned_to?: string
  search?: string
  limit?: number
  offset?: number
}

export async function getInvestigations(token: string, params: InvestigationListParams = {}) {
  const response = await api.get<InvestigationListResponse>('/api/v1/investigations', {
    headers: authHeaders(token),
    params,
  })
  return response.data
}

export async function getInvestigation(token: string, investigationId: string) {
  const response = await api.get<InvestigationDetailResponse>(
    `/api/v1/investigations/${investigationId}`,
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function approveInvestigation(token: string, investigationId: string, reason?: string) {
  const response = await api.post<InvestigationMutationResponse>(
    `/api/v1/investigations/${investigationId}/approve`,
    { reason: reason?.trim() || undefined },
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function rejectInvestigation(token: string, investigationId: string, reason: string) {
  const response = await api.post<InvestigationMutationResponse>(
    `/api/v1/investigations/${investigationId}/reject`,
    { reason: reason.trim() },
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function updateInvestigationStatus(
  token: string,
  investigationId: string,
  payload: { status: string; reason?: string; conclusion?: string },
) {
  const response = await api.patch<InvestigationMutationResponse>(
    `/api/v1/investigations/${investigationId}/status`,
    {
      status: payload.status,
      reason: payload.reason?.trim() || undefined,
      conclusion: payload.conclusion?.trim() || undefined,
    },
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function assignInvestigation(
  token: string,
  investigationId: string,
  assignedAuthorityId: string | null,
) {
  const response = await api.patch<InvestigationMutationResponse>(
    `/api/v1/investigations/${investigationId}/assign`,
    { assigned_authority_id: assignedAuthorityId },
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function recordInvestigationConclusion(
  token: string,
  investigationId: string,
  conclusion: string,
) {
  const response = await api.patch<InvestigationMutationResponse>(
    `/api/v1/investigations/${investigationId}/conclusion`,
    { conclusion: conclusion.trim() },
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function reviewEvidenceSubmission(
  token: string,
  investigationId: string,
  submissionId: string,
  payload: { status: 'under_review' | 'accepted' | 'rejected'; review_notes?: string },
) {
  const response = await api.patch<SubmissionReviewResponse>(
    `/api/v1/investigations/${investigationId}/submissions/${submissionId}`,
    {
      status: payload.status,
      review_notes: payload.review_notes?.trim() || undefined,
    },
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function getInvestigationMonitoring(token: string) {
  const response = await api.get<InvestigationMonitoringResponse>(
    '/api/v1/investigations/monitoring',
    { headers: authHeaders(token) },
  )
  return response.data
}

// ---------------------------------------------------------------------------
// Evidence requests
// ---------------------------------------------------------------------------
export interface CreateEvidenceRequestPayload {
  investigation_id: string
  requested_evidence_type: string
  request_description: string
  target_area_label?: string
  target_area_latitude?: number
  target_area_longitude?: number
  expires_at?: string
}

export async function createEvidenceRequest(token: string, payload: CreateEvidenceRequestPayload) {
  const response = await api.post<EvidenceRequestCreateResponse>(
    '/api/v1/evidence-requests',
    payload,
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function getEvidenceRequests(
  token: string,
  params: { status?: string; investigation_id?: string; limit?: number; offset?: number } = {},
) {
  const response = await api.get<EvidenceRequestListResponse>('/api/v1/evidence-requests', {
    headers: authHeaders(token),
    params,
  })
  return response.data
}

export async function getEvidenceRequest(token: string, requestId: string) {
  const response = await api.get<EvidenceRequestDetailResponse>(
    `/api/v1/evidence-requests/${requestId}`,
    { headers: authHeaders(token) },
  )
  return response.data
}

export interface SubmitEvidencePayload {
  observation?: string
  file_type?: string
  storage_path?: string
  latitude?: number
  longitude?: number
  consent_given: boolean
}

export async function submitEvidence(
  token: string,
  requestId: string,
  payload: SubmitEvidencePayload,
) {
  const response = await api.post<EvidenceSubmitResponse>(
    `/api/v1/evidence-requests/${requestId}/submit`,
    payload,
    { headers: authHeaders(token) },
  )
  return response.data
}

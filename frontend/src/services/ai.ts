import { api } from './api'
import type {
  AiAdminSummary,
  AiAnalysesResponse,
  AiComplaintAnalysisResponse,
  AiGroupDetailResponse,
  AiGroupsResponse,
  AiJobsResponse,
  AiMyAnalysesResponse,
  AiRiskAssessment,
} from '../types/ai'

function authHeaders(token: string) {
  return { Authorization: `Bearer ${token}` }
}

export async function getComplaintAiAnalysis(token: string, complaintId: string) {
  const response = await api.get<AiComplaintAnalysisResponse>(
    `/api/v1/ai/analysis/${complaintId}`,
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function triggerComplaintAiAnalysis(token: string, complaintId: string) {
  const response = await api.post<{ complaint_id: string; status: string; scheduled: boolean; message: string }>(
    `/api/v1/ai/analyze-complaint/${complaintId}`,
    {},
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function getMyAiAnalyses(token: string, limit = 50) {
  const response = await api.get<AiMyAnalysesResponse>('/api/v1/ai/my-analyses', {
    headers: authHeaders(token),
    params: { limit },
  })
  return response.data
}

export async function getAiRiskAssessment(token: string, complaintId: string) {
  const response = await api.get<{ risk_assessment: AiRiskAssessment; preliminary: boolean }>(
    `/api/v1/ai/risk-assessments/${complaintId}`,
    { headers: authHeaders(token) },
  )
  return response.data.risk_assessment
}

export async function getAiGroups(token: string, params: { limit?: number; offset?: number } = {}) {
  const response = await api.get<AiGroupsResponse>('/api/v1/ai/groups', {
    headers: authHeaders(token),
    params,
  })
  return response.data
}

export async function getAiGroup(token: string, groupId: string) {
  const response = await api.get<AiGroupDetailResponse>(`/api/v1/ai/groups/${groupId}`, {
    headers: authHeaders(token),
  })
  return response.data
}

export async function getAiAnalyses(
  token: string,
  params: { status?: string; limit?: number; offset?: number } = {},
) {
  const response = await api.get<AiAnalysesResponse>('/api/v1/ai/analyses', {
    headers: authHeaders(token),
    params,
  })
  return response.data
}

export async function getAiJobs(
  token: string,
  params: { status?: string; limit?: number; offset?: number } = {},
) {
  const response = await api.get<AiJobsResponse>('/api/v1/ai/jobs', {
    headers: authHeaders(token),
    params,
  })
  return response.data
}

export async function getAdminAiSummary(token: string) {
  const response = await api.get<AiAdminSummary>('/api/v1/ai/admin/summary', {
    headers: authHeaders(token),
  })
  return response.data
}

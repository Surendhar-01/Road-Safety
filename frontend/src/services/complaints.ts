import { api } from './api'
import type { Complaint, ComplaintEvidence } from '../types/complaints'

export interface ComplaintFilters {
  search?: string
  category?: string
  severity?: string
  status?: string
  offset?: number
  limit?: number
}

export async function createComplaint(
  token: string,
  payload: {
    title: string
    description: string
    category: string
    severity: string
    observation_type: string
    latitude: number
    longitude: number
    address?: string
    road_name?: string
    observed_at: string
  },
) {
  const response = await api.post<{ complaint: Complaint }>(
    '/api/v1/complaints',
    payload,
    { headers: { Authorization: `Bearer ${token}` } },
  )
  return response.data.complaint
}

export async function getMyComplaints(token: string, filters: ComplaintFilters = {}) {
  const response = await api.get<{ complaints: Complaint[] }>('/api/v1/complaints/my', {
    headers: { Authorization: `Bearer ${token}` },
    params: filters,
  })
  return response.data.complaints
}

export async function getComplaints(token: string, filters: ComplaintFilters = {}) {
  const response = await api.get<{ complaints: Complaint[] }>('/api/v1/complaints', {
    headers: { Authorization: `Bearer ${token}` },
    params: filters,
  })
  return response.data.complaints
}

export async function getComplaint(token: string, complaintId: string) {
  const response = await api.get<{ complaint: Complaint }>(
    `/api/v1/complaints/${complaintId}`,
    { headers: { Authorization: `Bearer ${token}` } },
  )
  return response.data.complaint
}

export async function updateComplaintStatus(
  token: string,
  complaintId: string,
  status: string,
) {
  const response = await api.patch<{ complaint: Complaint }>(
    `/api/v1/complaints/${complaintId}/status`,
    { status },
    { headers: { Authorization: `Bearer ${token}` } },
  )
  return response.data.complaint
}

export async function addEvidence(
  token: string,
  complaintId: string,
  payload: {
    file_type: string
    storage_path: string
    captured_at?: string
    latitude?: number
    longitude?: number
  },
) {
  await api.post(
    `/api/v1/complaints/${complaintId}/evidence`,
    payload,
    { headers: { Authorization: `Bearer ${token}` } },
  )
}

export async function getEvidence(token: string, complaintId: string) {
  const response = await api.get<{ evidence: ComplaintEvidence[] }>(
    `/api/v1/complaints/${complaintId}/evidence`,
    { headers: { Authorization: `Bearer ${token}` } },
  )
  return response.data.evidence
}

import { api } from './api'

export interface Citizen {
  id: string
  full_name: string | null
  email: string | null
  phone_number: string | null
  profile_image_url: string | null
  account_status: 'active' | 'suspended'
  created_at: string
  updated_at: string
  last_login_at: string | null
  total_reports?: number
  resolved_reports?: number
  complaint_counts?: { total: number; pending: number; under_review: number; resolved: number; rejected: number }
  evidence_count?: number
  recent_complaints?: CitizenComplaint[]
}

export interface CitizenComplaint {
  id: string
  title: string
  category: string
  address: string | null
  road_name: string | null
  severity: string
  status: string
  created_at: string
  ai_status?: { status: string }[]
}

export interface CitizenFilters {
  search?: string
  account_status?: string
  registered_from?: string
  registered_to?: string
  sort?: 'name' | 'registered'
  direction?: 'asc' | 'desc'
  offset?: number
  limit?: number
}

export async function getCitizens(token: string, filters: CitizenFilters = {}) {
  const response = await api.get<{ citizens: Citizen[]; total: number }>('/api/v1/admin/citizens', {
    headers: { Authorization: `Bearer ${token}` }, params: filters,
  })
  return response.data
}

export async function getCitizenStatistics(token: string) {
  const response = await api.get('/api/v1/admin/citizens/statistics', { headers: { Authorization: `Bearer ${token}` } })
  return response.data as { total_citizens: number; active_citizens: number; suspended_citizens: number; new_registrations: number; registrations_over_time: { month: string; count: number }[]; complaints_by_citizens: number }
}

export async function getCitizen(token: string, citizenId: string) {
  const response = await api.get<{ citizen: Citizen }>(`/api/v1/admin/citizens/${citizenId}`, { headers: { Authorization: `Bearer ${token}` } })
  return response.data.citizen
}

export async function getCitizenActivity(token: string, citizenId: string) {
  const response = await api.get<{ activities: { id: string; action: string; description: string; created_at: string; actor?: { full_name: string; role: string } }[] }>(`/api/v1/admin/citizens/${citizenId}/activity`, { headers: { Authorization: `Bearer ${token}` } })
  return response.data.activities
}

export async function editCitizen(token: string, id: string, values: { full_name: string; phone_number: string }) {
  return api.patch(`/api/v1/admin/citizens/${id}`, values, { headers: { Authorization: `Bearer ${token}` } })
}

export async function changeCitizenStatus(token: string, id: string, status: 'active' | 'suspended', reason?: string) {
  return api.patch(`/api/v1/admin/citizens/${id}/status`, { status, reason }, { headers: { Authorization: `Bearer ${token}` } })
}

export async function resetCitizenPassword(token: string, id: string) {
  return api.post(`/api/v1/admin/citizens/${id}/reset-password`, {}, { headers: { Authorization: `Bearer ${token}` } })
}

export async function exportCitizens(token: string, filters: CitizenFilters = {}) {
  const response = await api.get<Blob>('/api/v1/admin/citizens/export', {
    headers: { Authorization: `Bearer ${token}` }, params: filters, responseType: 'blob',
  })
  return response.data
}

import { api } from './api'
import type {
  Authority,
  AuthorityActivity,
  AuthorityFormValues,
  AuthorityListResponse,
  AuthorityStatistics,
  AuthorityStatus,
} from '../types/authority'

function auth(token: string) {
  return { headers: { Authorization: `Bearer ${token}` } }
}

export async function getAuthorityStatistics(token: string) {
  const response = await api.get<{ statistics: AuthorityStatistics }>(
    '/api/v1/admin/authorities/statistics',
    auth(token),
  )
  return response.data.statistics
}

export async function getAuthorities(
  token: string,
  params: {
    search?: string
    authority_type?: string
    state?: string
    district?: string
    status?: string
    sort?: string
    offset?: number
    limit?: number
  } = {},
) {
  const response = await api.get<AuthorityListResponse>('/api/v1/admin/authorities', {
    ...auth(token),
    params,
  })
  return response.data
}

export async function createAuthority(token: string, payload: AuthorityFormValues) {
  const response = await api.post<{
    authority: Authority
    password_setup_email_sent: boolean
  }>('/api/v1/admin/authorities', payload, auth(token))
  return response.data
}

export async function updateAuthority(
  token: string,
  authorityId: string,
  payload: Partial<AuthorityFormValues>,
) {
  const response = await api.patch<{ authority: Authority }>(
    `/api/v1/admin/authorities/${authorityId}`,
    payload,
    auth(token),
  )
  return response.data.authority
}

export async function updateAuthorityStatus(
  token: string,
  authorityId: string,
  status: AuthorityStatus,
  reason?: string,
) {
  const response = await api.patch<{ authority: Authority }>(
    `/api/v1/admin/authorities/${authorityId}/status`,
    { status, reason },
    auth(token),
  )
  return response.data.authority
}

export async function getAuthorityActivity(token: string, authorityId: string) {
  const response = await api.get<{ activity: AuthorityActivity[]; has_more: boolean }>(
    `/api/v1/admin/authorities/${authorityId}/activity`,
    auth(token),
  )
  return response.data
}

export async function resetAuthorityPassword(token: string, authorityId: string) {
  const response = await api.post<{ requested: boolean; email: string }>(
    `/api/v1/admin/authorities/${authorityId}/reset-password`,
    {},
    auth(token),
  )
  return response.data
}

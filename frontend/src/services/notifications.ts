import { api } from './api'
import type { AppNotification, NotificationListResponse } from '../types/risks'

function authHeaders(token: string) {
  return { Authorization: `Bearer ${token}` }
}

export async function getNotifications(
  token: string,
  params: {
    unread_only?: boolean
    notification_type?: string
    limit?: number
    offset?: number
  } = {},
) {
  const response = await api.get<NotificationListResponse>('/api/v1/notifications', {
    headers: authHeaders(token),
    params,
  })
  return response.data
}

export async function markNotificationRead(token: string, notificationId: string) {
  const response = await api.patch<{ notification: AppNotification }>(
    `/api/v1/notifications/${notificationId}/read`,
    {},
    { headers: authHeaders(token) },
  )
  return response.data
}

export async function markAllNotificationsRead(token: string) {
  const response = await api.post<{ status: string; message: string }>(
    '/api/v1/notifications/read-all',
    {},
    { headers: authHeaders(token) },
  )
  return response.data
}

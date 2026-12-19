import axios from 'axios'
import { environment } from '../config/environment'

export const api = axios.create({
  baseURL: environment.apiBaseUrl,
  // Some endpoints aggregate several Supabase queries; allow enough time on
  // slower connections so opening a complaint does not fail with a timeout.
  timeout: 45_000,
})

interface ValidationIssue {
  msg?: unknown
}

export function getErrorMessage(error: unknown, fallback: string): string {
  if (axios.isAxiosError(error)) {
    const detail = (error.response?.data as { detail?: unknown } | undefined)?.detail
    if (typeof detail === 'string' && detail.trim()) return detail
    if (Array.isArray(detail)) {
      const messages = (detail as ValidationIssue[])
        .map((item) => (item && typeof item.msg === 'string' ? item.msg : ''))
        .filter(Boolean)
      if (messages.length > 0) return messages.join('. ')
    }
    if (!error.response) {
      return error.code === 'ECONNABORTED'
        ? 'The request timed out. Please try again.'
        : 'Could not reach the server. Check your connection and try again.'
    }
  }
  if (error instanceof Error && error.message) return error.message
  return fallback
}

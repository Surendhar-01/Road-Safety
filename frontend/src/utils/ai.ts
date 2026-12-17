import type { AiLabels } from '../types/ai'

export const DEFAULT_AI_LABELS: AiLabels = {
  citizen_submitted: 'Citizen-submitted information',
  ai_findings: 'AI-generated preliminary findings',
  verification: 'Not authority-verified — requires human review',
  risk_disclaimer:
    'AI-generated preliminary risk estimate. Not a verified engineering assessment and not an official safety decision.',
}

export function formatPercent(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return '—'
  return `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%`
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString()
}

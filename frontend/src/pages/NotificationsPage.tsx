import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  Bell,
  Camera,
  Check,
  CheckCheck,
  CheckCircle2,
  ChevronRight,
  ClipboardCheck,
  RefreshCw,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../services/api'
import {
  getNotifications,
  markAllNotificationsRead,
  markNotificationRead,
} from '../services/notifications'
import type {
  AppNotification,
  NotificationListResponse,
  NotificationType,
  RoleName,
} from '../types/risks'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { Loading } from '../components/Loading'
import { formatDateTime } from '../utils/ai'

const TYPE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: '', label: 'All notification types' },
  { value: 'investigation_status', label: 'Investigation status updates' },
  { value: 'investigation_completed', label: 'Investigation completed' },
  { value: 'evidence_request', label: 'Evidence requests' },
  { value: 'evidence_submission', label: 'Evidence submission updates' },
]

const TYPE_META: Record<
  NotificationType,
  { label: string; icon: LucideIcon; className: string }
> = {
  investigation_status: {
    label: 'Investigation update',
    icon: Activity,
    className: 'border-blue-200 bg-blue-50 text-blue-700',
  },
  investigation_completed: {
    label: 'Investigation completed',
    icon: CheckCircle2,
    className: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  },
  evidence_request: {
    label: 'Evidence request',
    icon: Camera,
    className: 'border-violet-200 bg-violet-50 text-violet-800',
  },
  evidence_submission: {
    label: 'Evidence submission',
    icon: ClipboardCheck,
    className: 'border-amber-200 bg-amber-50 text-amber-800',
  },
}

function relatedLink(
  role: RoleName,
  notification: AppNotification,
): { to: string; label: string } | null {
  const base = role === 'authority' ? '/authority' : role === 'admin' ? '/admin' : '/citizen'
  if (notification.related_investigation_id) {
    return {
      to: `${base}/investigations?focus=${notification.related_investigation_id}`,
      label:
        role === 'authority'
          ? 'Open investigation workflow'
          : role === 'admin'
            ? 'Inspect investigation (read-only)'
            : 'Open related investigation',
    }
  }
  if (notification.related_evidence_request_id) {
    if (role === 'citizen') {
      return {
        to: `/citizen/investigations?request=${notification.related_evidence_request_id}`,
        label: 'Open evidence request',
      }
    }
    return { to: `${base}/investigations`, label: 'Open investigations' }
  }
  if (notification.related_risk_discovery_id) {
    return {
      to: role === 'admin' ? '/admin/risk' : `${base}/risks`,
      label: 'Open risk discoveries',
    }
  }
  return null
}

export function NotificationsPage({ role }: { role: RoleName }) {
  const { session } = useAuth()
  const token = session?.access_token
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [typeFilter, setTypeFilter] = useState('')
  const [data, setData] = useState<NotificationListResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  const [notice, setNotice] = useState('')
  const [busyId, setBusyId] = useState<string | null>(null)
  const [markingAll, setMarkingAll] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    getNotifications(token, {
      unread_only: unreadOnly || undefined,
      notification_type: typeFilter || undefined,
      limit: 100,
    })
      .then((result) => {
        if (cancelled) return
        setData(result)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load your notifications.'))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [token, unreadOnly, typeFilter, refreshKey])

  const markRead = async (notification: AppNotification) => {
    if (!token || busyId || markingAll) return
    setBusyId(notification.id)
    setActionError('')
    setNotice('')
    try {
      await markNotificationRead(token, notification.id)
      setRefreshKey((value) => value + 1)
    } catch (requestError: unknown) {
      setActionError(getErrorMessage(requestError, 'Could not mark the notification as read.'))
    } finally {
      setBusyId(null)
    }
  }

  const markAllRead = async () => {
    if (!token || markingAll || busyId) return
    setMarkingAll(true)
    setActionError('')
    setNotice('')
    try {
      await markAllNotificationsRead(token)
      setNotice('All of your notifications are marked as read.')
      setRefreshKey((value) => value + 1)
    } catch (requestError: unknown) {
      setActionError(getErrorMessage(requestError, 'Could not mark all notifications as read.'))
    } finally {
      setMarkingAll(false)
    }
  }

  const notifications = data?.notifications ?? []
  const unreadCount = data?.unread_count ?? 0
  const isCitizen = role === 'citizen'
  const description = isCitizen
    ? 'In-app updates about investigations linked to your reports, optional evidence requests and reviews of contributions you chose to submit. Only notifications addressed to your account are shown here.'
    : role === 'authority'
      ? 'In-app updates about investigation approvals, assignments, citizen evidence submissions, published evidence requests and completed investigations. Only notifications addressed to your account are shown here.'
      : 'In-app updates addressed to your account. Only your own notifications are shown here.'

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm text-slate-500">
            {role === 'authority' ? 'Authority' : role === 'admin' ? 'Admin' : 'Citizen'}
          </p>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-bold text-slate-950">
            <Bell size={24} className="text-blue-600" aria-hidden="true" /> Notifications
          </h1>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">{description}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setRefreshKey((value) => value + 1)}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-3 text-sm font-medium text-slate-600 hover:bg-slate-50"
          >
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh
          </button>
          <button
            type="button"
            onClick={() => void markAllRead()}
            disabled={markingAll || loading || unreadCount === 0 || busyId !== null}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <CheckCheck size={16} aria-hidden="true" />
            {markingAll ? 'Marking all...' : 'Mark all as read'}
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <p className="inline-flex items-center gap-2 rounded-full border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-800">
          <Bell size={13} aria-hidden="true" /> {unreadCount} unread
        </p>
        <label className="text-xs font-semibold text-slate-600">
          Notification type
          <select
            aria-label="Filter notifications by type"
            className="ml-2 mt-1 min-h-11 w-full min-w-56 rounded-xl border border-slate-300 bg-white px-2 text-sm font-normal sm:mt-0 sm:w-auto"
            value={typeFilter}
            onChange={(event) => setTypeFilter(event.target.value)}
          >
            {TYPE_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm font-medium text-slate-700">
          <input
            type="checkbox"
            checked={unreadOnly}
            onChange={(event) => setUnreadOnly(event.target.checked)}
            className="h-4 w-4 rounded border-slate-300"
          />
          Show unread only
        </label>
        <p className="ml-auto text-xs text-slate-500" role="status">
          {loading ? 'Loading...' : `${notifications.length} shown`}
        </p>
      </div>

      {error && <ErrorState message={error} />}
      {actionError && <ErrorState message={actionError} />}
      {notice && (
        <p
          className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm font-medium text-emerald-800"
          role="status"
        >
          {notice}
        </p>
      )}

      {loading && !data ? (
        <Loading label="Loading notifications..." />
      ) : notifications.length === 0 ? (
        <EmptyState
          icon={Bell}
          title={unreadOnly || typeFilter ? 'No notifications match your filters' : 'No notifications yet'}
          description={
            unreadOnly || typeFilter
              ? 'Try clearing the unread filter or selecting a different notification type.'
              : isCitizen
                ? 'Updates about investigations linked to your reports, new evidence requests and contributions you submit will appear here.'
                : 'Workflow updates relevant to your role will appear here. Notifications are only sent to authorised recipients.'
          }
        />
      ) : (
        <section className="space-y-3" aria-label="Notifications list">
          {notifications.map((notification) => {
            const meta = TYPE_META[notification.notification_type] ?? {
              label: notification.notification_type,
              icon: Bell,
              className: 'border-slate-200 bg-slate-50 text-slate-700',
            }
            const Icon = meta.icon
            const link = relatedLink(role, notification)
            const isBusy = busyId === notification.id
            return (
              <article
                key={notification.id}
                className={`rounded-2xl border p-4 ${
                  notification.is_read
                    ? 'border-slate-200 bg-white'
                    : 'border-blue-200 bg-blue-50/30'
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex min-w-0 items-start gap-3">
                    <span
                      className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full border ${meta.className}`}
                    >
                      <Icon size={16} aria-hidden="true" />
                    </span>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h2 className="font-bold text-slate-950">{notification.title}</h2>
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${meta.className}`}
                        >
                          {meta.label}
                        </span>
                        {!notification.is_read && (
                          <span className="inline-flex items-center gap-1 rounded-full bg-blue-600 px-2 py-0.5 text-[11px] font-semibold text-white">
                            Unread
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 whitespace-pre-wrap text-sm leading-6 text-slate-700">
                        {notification.message}
                      </p>
                      <p className="mt-1.5 text-xs text-slate-500">
                        {formatDateTime(notification.created_at)}
                        {notification.read_at
                          ? ` · Read ${formatDateTime(notification.read_at)}`
                          : ''}
                      </p>
                    </div>
                  </div>
                  <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto sm:flex-col sm:items-end">
                    {link && (
                      <Link
                        to={link.to}
                        className="inline-flex min-h-10 items-center gap-1 rounded-xl border border-blue-200 bg-white px-3 text-xs font-semibold text-blue-700 hover:bg-blue-50"
                      >
                        {link.label} <ChevronRight size={14} aria-hidden="true" />
                      </Link>
                    )}
                    {!notification.is_read && (
                      <button
                        type="button"
                        onClick={() => void markRead(notification)}
                        disabled={busyId !== null || markingAll}
                        className="inline-flex min-h-10 items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
                      >
                        <Check size={14} aria-hidden="true" />
                        {isBusy ? 'Saving...' : 'Mark as read'}
                      </button>
                    )}
                  </div>
                </div>
              </article>
            )
          })}
        </section>
      )}

      <p className="text-xs text-slate-500">
        Showing up to 100 of your most recent notifications. Notifications are targeted to specific
        recipients; RoadSage does not send unsolicited mass notifications.
      </p>
    </div>
  )
}

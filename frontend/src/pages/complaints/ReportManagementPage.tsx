import { useEffect, useState } from 'react'
import { Search, FileText } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../hooks/useAuth'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import { getErrorMessage } from '../../services/api'
import { getComplaints, updateComplaintStatus } from '../../services/complaints'
import type { Complaint } from '../../types/complaints'
import { Loading } from '../../components/Loading'
import { EmptyState } from '../../components/EmptyState'
import { ErrorState } from '../../components/ErrorState'

const CATEGORIES = [
  'Potholes and damaged roads',
  'Poor street lighting',
  'Missing or damaged road signs',
  'Faded road markings',
  'Unsafe pedestrian crossings',
  'Blocked footpaths',
  'Poor road visibility',
  'Waterlogging and drainage issues',
  'Dangerous road conditions',
  'Other',
]

export function ReportManagementPage({ role }: { role: 'authority' | 'admin' }) {
  const { session } = useAuth()
  const [reports, setReports] = useState<Complaint[] | null>(null)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [severity, setSeverity] = useState('')
  const [status, setStatus] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)
  const [updatingId, setUpdatingId] = useState<string | null>(null)
  const debouncedSearch = useDebouncedValue(search.trim(), 300)

  useEffect(() => {
    if (!session) return
    let cancelled = false
    getComplaints(session.access_token, {
      search: debouncedSearch || undefined,
      category: category || undefined,
      severity: severity || undefined,
      status: status || undefined,
      limit: 100,
    })
      .then((data) => {
        if (cancelled) return
        setReports(data)
        setError('')
      })
      .catch((requestError: unknown) => {
        if (cancelled) return
        setError(getErrorMessage(requestError, 'Could not load reports.'))
      })
    return () => {
      cancelled = true
    }
  }, [session, debouncedSearch, category, severity, status, refreshKey])

  const changeStatus = async (complaintId: string, nextStatus: string) => {
    if (!session) return
    setError('')
    setUpdatingId(complaintId)
    try {
      await updateComplaintStatus(session.access_token, complaintId, nextStatus)
      setRefreshKey((key) => key + 1)
    } catch (requestError: unknown) {
      setError(getErrorMessage(requestError, 'Could not update report status.'))
    } finally {
      setUpdatingId(null)
    }
  }

  const detailBase = role === 'authority' ? '/authority/reports' : '/admin/reports'

  return (
    <div className="space-y-5">
      <div><p className="text-sm text-slate-500">{role === 'authority' ? 'Authority reports' : 'Admin reports'}</p><h1 className="mt-1 text-2xl font-bold text-slate-950">Report Management</h1></div>
      {error && <ErrorState message={error} />}
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="relative"><Search className="absolute left-3 top-3.5 text-slate-400" size={18} /><input aria-label="Search reports" placeholder="Search reports" className="min-h-12 w-full rounded-xl border border-slate-300 pl-10 pr-3" value={search} onChange={(event) => setSearch(event.target.value)} /></div>
        <select aria-label="Filter category" className="min-h-12 rounded-xl border border-slate-300 px-3" value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>{CATEGORIES.map((item) => <option key={item} value={item}>{item}</option>)}</select>
        <select aria-label="Filter severity" className="min-h-12 rounded-xl border border-slate-300 px-3" value={severity} onChange={(event) => setSeverity(event.target.value)}><option value="">All severities</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="critical">Critical</option></select>
        <select aria-label="Filter status" className="min-h-12 rounded-xl border border-slate-300 px-3" value={status} onChange={(event) => setStatus(event.target.value)}><option value="">All statuses</option><option value="submitted">Submitted</option><option value="under_review">Under Review</option><option value="investigation_required">Investigation Required</option><option value="investigating">Investigating</option><option value="resolved">Resolved</option><option value="rejected">Rejected</option></select>
      </div>
      {reports === null && !error ? <Loading label="Loading reports..." /> : reports && reports.length === 0 ? <EmptyState icon={FileText} title="No reports found" description="No complaints match the current filters." /> : reports ? (
        <div className="space-y-3">
          {reports.map((report) => (
            <article key={report.id} className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
                <div className="min-w-0"><Link to={`${detailBase}/${report.id}`} className="font-bold text-blue-700 hover:underline">{report.title}</Link><p className="mt-1 text-sm text-slate-500">{report.category} · <span className="capitalize">{report.severity}</span></p><p className="mt-1 text-xs text-slate-400">{new Date(report.created_at).toLocaleString()}</p></div>
                {role === 'authority' ? (
                  <select aria-label={`Status for ${report.title}`} disabled={updatingId === report.id} className="min-h-11 rounded-xl border border-slate-300 px-3 disabled:opacity-60" value={report.status} onChange={(event) => changeStatus(report.id, event.target.value)}>
                    <option value="submitted">Submitted</option><option value="under_review">Under Review</option><option value="investigation_required">Investigation Required</option><option value="investigating">Investigating</option><option value="resolved">Resolved</option><option value="rejected">Rejected</option>
                  </select>
                ) : (
                  <span className="rounded-full bg-slate-100 px-3 py-2 text-xs font-semibold capitalize text-slate-700">{report.status.replaceAll('_', ' ')}</span>
                )}
              </div>
            </article>
          ))}
        </div>
      ) : null}
    </div>
  )
}

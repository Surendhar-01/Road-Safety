import { useEffect, useState } from 'react'
import { FileText, Search } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../hooks/useAuth'
import { useDebouncedValue } from '../../hooks/useDebouncedValue'
import { getErrorMessage } from '../../services/api'
import { getMyComplaints } from '../../services/complaints'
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

export function MyReportsPage() {
  const { session } = useAuth()
  const [reports, setReports] = useState<Complaint[] | null>(null)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [status, setStatus] = useState('')
  const debouncedSearch = useDebouncedValue(search.trim(), 300)

  useEffect(() => {
    if (!session) return
    let cancelled = false
    getMyComplaints(session.access_token, {
      search: debouncedSearch || undefined,
      category: category || undefined,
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
  }, [session, debouncedSearch, category, status])

  return (
    <div className="space-y-5">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div><p className="text-sm text-slate-500">Citizen reports</p><h1 className="mt-1 text-2xl font-bold text-slate-950">My Reports</h1></div>
        <Link to="/citizen/reports/new" className="flex min-h-12 items-center justify-center rounded-xl bg-blue-600 px-5 font-semibold text-white">Submit report</Link>
      </div>
      {error && <ErrorState message={error} />}
      <div className="grid gap-3 sm:grid-cols-3">
        <div className="relative"><Search className="absolute left-3 top-3.5 text-slate-400" size={18} /><input aria-label="Search reports" placeholder="Search reports" className="min-h-12 w-full rounded-xl border border-slate-300 pl-10 pr-3" value={search} onChange={(event) => setSearch(event.target.value)} /></div>
        <select aria-label="Filter category" className="min-h-12 rounded-xl border border-slate-300 px-3" value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>{CATEGORIES.map((item) => <option key={item} value={item}>{item}</option>)}</select>
        <select aria-label="Filter status" className="min-h-12 rounded-xl border border-slate-300 px-3" value={status} onChange={(event) => setStatus(event.target.value)}><option value="">All statuses</option><option value="submitted">Submitted</option><option value="under_review">Under Review</option><option value="investigation_required">Investigation Required</option><option value="investigating">Investigating</option><option value="resolved">Resolved</option><option value="rejected">Rejected</option></select>
      </div>
      {reports === null && !error ? <Loading label="Loading reports..." /> : reports && reports.length === 0 ? <EmptyState icon={FileText} title="No reports found" description="No reports match the current filters, or you have not submitted a report yet." /> : reports ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {reports.map((report) => (
            <Link key={report.id} to={`/citizen/reports/${report.id}`} className="rounded-2xl border border-slate-200 bg-white p-5 hover:border-blue-300">
              <div className="flex items-start justify-between gap-3"><h2 className="font-bold text-slate-900">{report.title}</h2><span className="rounded-full bg-blue-50 px-2 py-1 text-xs font-semibold text-blue-700">{report.status.replaceAll('_', ' ')}</span></div>
              <p className="mt-3 text-sm text-slate-600">{report.category}</p>
              <p className="mt-2 text-xs font-semibold capitalize text-slate-500">{report.severity} severity</p>
              <p className="mt-3 text-xs text-slate-400">{new Date(report.created_at).toLocaleString()}</p>
            </Link>
          ))}
        </div>
      ) : null}
    </div>
  )
}

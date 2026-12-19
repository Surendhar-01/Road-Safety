import { useCallback, useEffect, useMemo, useState } from 'react'
import { useForm } from 'react-hook-form'
import type { UseFormRegister } from 'react-hook-form'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import {
  Activity,
  Check,
  ChevronLeft,
  ChevronRight,
  Eye,
  KeyRound,
  MoreVertical,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  ShieldOff,
  UserRound,
  X,
} from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import {
  createAuthority,
  getAuthorities,
  getAuthorityActivity,
  getAuthorityStatistics,
  resetAuthorityPassword,
  updateAuthority,
  updateAuthorityStatus,
} from '../services/authorities'
import { getErrorMessage } from '../services/api'
import { AUTHORITY_TYPES } from '../types/authority'
import type {
  Authority,
  AuthorityActivity,
  AuthorityFormValues,
  AuthorityStatistics,
  AuthorityStatus,
} from '../types/authority'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { Loading } from '../components/Loading'

const schema = z.object({
  full_name: z.string().trim().min(2, 'Enter the authority full name'),
  email: z.email('Enter a valid official email'),
  phone_number: z.string().trim().min(7, 'Enter a valid mobile number'),
  department: z.string().trim().min(2, 'Enter a department or organization'),
  designation: z.string().trim().min(2, 'Enter a designation'),
  employee_id: z.string().default(''),
  state: z.string().trim().min(2, 'Enter a state'),
  district: z.string().trim().min(2, 'Enter a district'),
  city: z.string().trim().min(2, 'Enter a city or local area'),
  office_address: z.string().trim().min(3, 'Enter an office address'),
  authority_type: z.string().min(1, 'Select an authority type'),
  account_status: z.enum(['pending_approval', 'active']),
})
type FormInput = z.input<typeof schema>
type FormValues = z.output<typeof schema>

const STATUS_LABELS: Record<AuthorityStatus, string> = {
  pending_approval: 'Pending Approval',
  active: 'Active',
  suspended: 'Suspended',
  rejected: 'Rejected',
}

const STATUS_STYLES: Record<AuthorityStatus, string> = {
  pending_approval: 'border-amber-200 bg-amber-50 text-amber-800',
  active: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  suspended: 'border-orange-200 bg-orange-50 text-orange-800',
  rejected: 'border-red-200 bg-red-50 text-red-700',
}

function StatusBadge({ status }: { status: AuthorityStatus }) {
  return (
    <span className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-semibold ${STATUS_STYLES[status]}`}>
      {STATUS_LABELS[status]}
    </span>
  )
}

function Field({
  label,
  name,
  register,
  error,
  type = 'text',
  required = true,
}: {
  label: string
  name: keyof AuthorityFormValues
  register: UseFormRegister<FormInput>
  error?: string
  type?: string
  required?: boolean
}) {
  return (
    <label className="block text-xs font-semibold text-slate-600">
      {label}{!required && <span className="ml-1 font-normal text-slate-400">Optional</span>}
      <input
        type={type}
        {...register(name)}
        className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm font-normal text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
      />
      {error && <span className="mt-1 block font-normal text-red-600">{error}</span>}
    </label>
  )
}

function AuthorityFormDialog({
  token,
  authority,
  onClose,
  onSaved,
}: {
  token: string
  authority: Authority | null
  onClose: () => void
  onSaved: (message: string) => void
}) {
  const [error, setError] = useState('')
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormInput, unknown, FormValues>({
    resolver: zodResolver(schema),
    defaultValues: authority
      ? {
          full_name: authority.full_name ?? '',
          email: authority.email ?? '',
          phone_number: authority.phone_number ?? '',
          department: authority.department ?? '',
          designation: authority.designation ?? '',
          employee_id: authority.employee_id ?? '',
          state: authority.state ?? '',
          district: authority.district ?? '',
          city: authority.city ?? '',
          office_address: authority.office_address ?? '',
          authority_type: authority.authority_type,
          account_status: authority.approval_status === 'active' ? 'active' : 'pending_approval',
        }
      : { authority_type: 'Other', account_status: 'pending_approval' },
  })

  const submit = async (values: AuthorityFormValues) => {
    setError('')
    try {
      if (authority) {
        await updateAuthority(token, authority.id, {
          full_name: values.full_name,
          phone_number: values.phone_number,
          department: values.department,
          designation: values.designation,
          employee_id: values.employee_id || null,
          state: values.state,
          district: values.district,
          city: values.city,
          office_address: values.office_address,
          authority_type: values.authority_type,
        })
        onSaved('Authority profile updated.')
      } else {
        const result = await createAuthority(token, values)
        onSaved(result.password_setup_email_sent
          ? 'Authority account created. A secure password setup email was sent.'
          : 'Authority account created, but the password setup email could not be sent. Use Reset Password to retry.')
      }
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not save the authority account.'))
    }
  }

  return (
    <div className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-slate-950/50 p-2 sm:p-5" role="dialog" aria-modal="true" aria-label={authority ? 'Edit authority' : 'Add authority'}>
      <form onSubmit={handleSubmit(submit)} className="my-2 w-full max-w-3xl rounded-2xl bg-white shadow-xl sm:my-5">
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-4 sm:px-6">
          <div>
            <h2 className="text-lg font-bold text-slate-950">{authority ? 'Edit Authority' : 'Add Authority'}</h2>
            <p className="mt-1 text-xs text-slate-500">All account and jurisdiction details are managed by an Admin.</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="grid size-10 place-items-center rounded-xl border border-slate-200 text-slate-600"><X size={18} /></button>
        </div>
        <div className="grid gap-4 p-4 sm:grid-cols-2 sm:p-6">
          {error && <div className="sm:col-span-2"><ErrorState message={error} /></div>}
          <Field label="Full Name" name="full_name" register={register} error={errors.full_name?.message} />
          <Field label="Official Email" name="email" register={register} error={errors.email?.message} type="email" required={!authority} />
          <Field label="Mobile Number" name="phone_number" register={register} error={errors.phone_number?.message} type="tel" />
          <Field label="Department / Organization" name="department" register={register} error={errors.department?.message} />
          <Field label="Designation" name="designation" register={register} error={errors.designation?.message} />
          <Field label="Employee ID" name="employee_id" register={register} error={errors.employee_id?.message} required={false} />
          <Field label="Assigned State" name="state" register={register} error={errors.state?.message} />
          <Field label="Assigned District" name="district" register={register} error={errors.district?.message} />
          <Field label="Assigned City / Local Area" name="city" register={register} error={errors.city?.message} />
          <label className="block text-xs font-semibold text-slate-600">
            Authority Type
            <select {...register('authority_type')} className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm font-normal text-slate-800">
              {AUTHORITY_TYPES.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
            {errors.authority_type?.message && <span className="mt-1 block text-red-600">{errors.authority_type.message}</span>}
          </label>
          <label className="block text-xs font-semibold text-slate-600">
            Account Status
            <select {...register('account_status')} disabled={Boolean(authority)} className="mt-1.5 min-h-11 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm font-normal text-slate-800 disabled:bg-slate-100">
              <option value="pending_approval">Pending Approval</option>
              <option value="active">Active</option>
            </select>
          </label>
          <Field label="Office Address" name="office_address" register={register} error={errors.office_address?.message} />
        </div>
        <div className="flex flex-col-reverse gap-2 border-t border-slate-200 p-4 sm:flex-row sm:justify-end sm:px-6">
          <button type="button" onClick={onClose} className="min-h-11 rounded-xl border border-slate-300 px-4 text-sm font-semibold text-slate-700">Cancel</button>
          <button type="submit" disabled={isSubmitting} className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white disabled:opacity-60">
            {isSubmitting ? 'Saving...' : <><Check size={16} />{authority ? 'Save Changes' : 'Create Authority'}</>}
          </button>
        </div>
      </form>
    </div>
  )
}

function AuthorityDetailsDialog({
  authority,
  token,
  onClose,
}: {
  authority: Authority
  token: string
  onClose: () => void
}) {
  const [activity, setActivity] = useState<AuthorityActivity[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  useEffect(() => {
    let cancelled = false
    getAuthorityActivity(token, authority.id)
      .then((result) => { if (!cancelled) setActivity(result.activity) })
      .catch((requestError: unknown) => { if (!cancelled) setError(getErrorMessage(requestError, 'Could not load activity.')) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [token, authority.id])
  const details: Array<[string, string | null | undefined]> = [
    ['Email', authority.email], ['Mobile', authority.phone_number], ['Employee ID', authority.employee_id],
    ['Department', authority.department], ['Designation', authority.designation], ['Authority Type', authority.authority_type],
    ['State', authority.state], ['District', authority.district], ['City / Local Area', authority.city],
    ['Office Address', authority.office_address], ['Created', authority.created_at ? new Date(authority.created_at).toLocaleString() : null],
    ['Last Login', authority.last_login_at ? new Date(authority.last_login_at).toLocaleString() : 'Not available'],
    ['Last Updated', authority.updated_at ? new Date(authority.updated_at).toLocaleString() : null],
  ]
  return (
    <div className="fixed inset-0 z-[100] flex items-start justify-center overflow-y-auto bg-slate-950/50 p-2 sm:p-5" role="dialog" aria-modal="true" aria-label="Authority details">
      <section className="my-2 w-full max-w-3xl rounded-2xl bg-white shadow-xl sm:my-5">
        <div className="flex items-start justify-between border-b border-slate-200 p-4 sm:p-6">
          <div><p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Authority profile</p><h2 className="mt-1 text-xl font-bold text-slate-950">{authority.full_name || 'Authority'}</h2><div className="mt-2"><StatusBadge status={authority.approval_status} /></div></div>
          <button type="button" onClick={onClose} aria-label="Close" className="grid size-10 place-items-center rounded-xl border border-slate-200"><X size={18} /></button>
        </div>
        <div className="p-4 sm:p-6">
          <h3 className="text-sm font-bold text-slate-900">Personal, professional & jurisdiction</h3>
          <dl className="mt-3 grid gap-2 sm:grid-cols-2">
            {details.map(([label, value]) => <div key={label} className="min-w-0 rounded-xl bg-slate-50 p-3"><dt className="text-xs text-slate-500">{label}</dt><dd className="mt-1 break-words text-sm font-medium text-slate-800">{value || '—'}</dd></div>)}
          </dl>
          <h3 className="mt-6 flex items-center gap-2 text-sm font-bold text-slate-900"><Activity size={16} className="text-blue-600" />Activity history</h3>
          {loading && <Loading label="Loading authority activity..." />}
          {error && <div className="mt-3"><ErrorState message={error} /></div>}
          {!loading && !error && activity.length === 0 && <p className="mt-3 text-sm text-slate-500">No activity recorded yet.</p>}
          <ol className="mt-3 space-y-3">
            {activity.map((item) => <li key={item.id} className="border-l-2 border-blue-200 pl-3"><p className="text-sm font-medium text-slate-800">{item.description}</p><p className="mt-1 text-xs text-slate-500">{new Date(item.created_at).toLocaleString()} · {item.action.replaceAll('_', ' ')}</p></li>)}
          </ol>
        </div>
      </section>
    </div>
  )
}

function nextStatus(status: AuthorityStatus): AuthorityStatus | null {
  if (status === 'pending_approval') return null
  if (status === 'active') return 'suspended'
  if (status === 'suspended') return 'active'
  return null
}

export function AdminAuthorityManagementPage() {
  const { session } = useAuth()
  const token = session?.access_token
  const [stats, setStats] = useState<AuthorityStatistics | null>(null)
  const [rows, setRows] = useState<Authority[]>([])
  const [count, setCount] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [search, setSearch] = useState('')
  const debouncedSearch = useDebouncedValue(search, 350)
  const [typeFilter, setTypeFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [stateFilter, setStateFilter] = useState('')
  const [sort, setSort] = useState('created_desc')
  const [page, setPage] = useState(0)
  const [refreshKey, setRefreshKey] = useState(0)
  const [formTarget, setFormTarget] = useState<Authority | null | undefined>(undefined)
  const [selected, setSelected] = useState<Authority | null>(null)
  const [openMenu, setOpenMenu] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<{ authority: Authority; status: AuthorityStatus } | null>(null)

  const pageSize = 10
  const reload = useCallback(() => setRefreshKey((value) => value + 1), [])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    setLoading(true)
    setError('')
    Promise.all([
      getAuthorityStatistics(token),
      getAuthorities(token, {
        search: debouncedSearch.trim() || undefined,
        authority_type: typeFilter || undefined,
        status: statusFilter || undefined,
        state: stateFilter.trim() || undefined,
        sort,
        offset: page * pageSize,
        limit: pageSize,
      }),
    ])
      .then(([statistics, list]) => {
        if (cancelled) return
        setStats(statistics)
        setRows(list.authorities)
        setCount(list.count)
      })
      .catch((requestError: unknown) => {
        if (!cancelled) setError(getErrorMessage(requestError, 'Could not load authority management data.'))
      })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [token, debouncedSearch, typeFilter, statusFilter, stateFilter, sort, page, refreshKey])

  const clearFilters = () => {
    setSearch('')
    setTypeFilter('')
    setStatusFilter('')
    setStateFilter('')
    setPage(0)
  }
  const saveMessage = (value: string) => {
    setFormTarget(undefined)
    setMessage(value)
    reload()
  }
  const actOnStatus = async () => {
    if (!confirm || !token) return
    const { authority, status } = confirm
    setConfirm(null)
    setError('')
    try {
      await updateAuthorityStatus(token, authority.id, status)
      setMessage(`Account ${STATUS_LABELS[status].toLowerCase()}.`)
      reload()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not update account status.'))
    }
  }
  const approve = async (authority: Authority) => {
    if (!token) return
    setOpenMenu(null)
    setError('')
    try {
      await updateAuthorityStatus(token, authority.id, 'active')
      setMessage('Authority account approved.')
      reload()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not approve account.'))
    }
  }
  const reject = async (authority: Authority) => {
    if (!token || !window.confirm(`Reject ${authority.full_name || 'this authority'}? This account will not be able to access authority services.`)) return
    setOpenMenu(null)
    try {
      await updateAuthorityStatus(token, authority.id, 'rejected', 'Rejected by administrator')
      setMessage('Authority account rejected.')
      reload()
    } catch (requestError) { setError(getErrorMessage(requestError, 'Could not reject account.')) }
  }
  const resetPassword = async (authority: Authority) => {
    if (!token || !window.confirm(`Send a secure password reset email to ${authority.email}?`)) return
    setOpenMenu(null)
    try {
      await resetAuthorityPassword(token, authority.id)
      setMessage(`Password reset email requested for ${authority.email}.`)
      reload()
    } catch (requestError) { setError(getErrorMessage(requestError, 'Could not request password reset.')) }
  }
  const statCards = useMemo(() => [
    { title: 'Total Authorities', value: stats?.total_authorities ?? 0, color: 'text-blue-600' },
    { title: 'Active Authorities', value: stats?.active_authorities ?? 0, color: 'text-emerald-600' },
    { title: 'Pending Authorities', value: stats?.pending_authorities ?? 0, color: 'text-amber-600' },
    { title: 'Suspended Authorities', value: stats?.suspended_authorities ?? 0, color: 'text-orange-600' },
  ], [stats])

  if (loading && !stats) return <Loading label="Loading authority management..." />

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div><p className="text-sm text-slate-500">Admin</p><h1 className="mt-1 text-2xl font-bold text-slate-950">Authority Management</h1><p className="mt-1 max-w-3xl text-sm text-slate-500">Manage road safety authorities, access permissions, and assigned jurisdictions.</p></div>
        <button type="button" onClick={() => { setFormTarget(null); setMessage('') }} className="inline-flex min-h-11 items-center gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700"><Plus size={17} /> Add Authority</button>
      </header>
      {message && <div role="status" className="flex items-start justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800"><span>{message}</span><button type="button" onClick={() => setMessage('')} aria-label="Dismiss message"><X size={16} /></button></div>}
      {error && <ErrorState message={error} />}

      <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4" aria-label="Authority statistics">
        {statCards.map((item) => <article key={item.title} className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5"><div className="flex items-start justify-between"><p className="text-sm text-slate-500">{item.title}</p><ShieldCheck size={19} className={item.color} /></div><p className="mt-2 text-3xl font-bold text-slate-950">{item.value}</p></article>)}
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-4">
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <label className="relative block sm:col-span-2 xl:col-span-2"><span className="sr-only">Search authorities</span><Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" /><input value={search} onChange={(event) => { setSearch(event.target.value); setPage(0) }} placeholder="Search name, email, employee ID, department" className="min-h-11 w-full rounded-xl border border-slate-300 pl-9 pr-3 text-sm outline-none focus:border-blue-500" /></label>
          <select aria-label="Filter by authority type" value={typeFilter} onChange={(event) => { setTypeFilter(event.target.value); setPage(0) }} className="min-h-11 rounded-xl border border-slate-300 bg-white px-3 text-sm"><option value="">All authority types</option>{AUTHORITY_TYPES.map((type) => <option key={type}>{type}</option>)}</select>
          <select aria-label="Filter by status" value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value); setPage(0) }} className="min-h-11 rounded-xl border border-slate-300 bg-white px-3 text-sm"><option value="">All statuses</option>{Object.entries(STATUS_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
          <div className="flex gap-2"><input aria-label="Filter by state" value={stateFilter} onChange={(event) => { setStateFilter(event.target.value); setPage(0) }} placeholder="State" className="min-h-11 min-w-0 flex-1 rounded-xl border border-slate-300 px-3 text-sm" /><select aria-label="Sort authorities" value={sort} onChange={(event) => setSort(event.target.value)} className="min-h-11 min-w-0 flex-1 rounded-xl border border-slate-300 bg-white px-2 text-sm"><option value="created_desc">Newest</option><option value="created_asc">Oldest</option><option value="name">Name A–Z</option></select></div>
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2"><button type="button" onClick={clearFilters} className="min-h-10 rounded-lg px-3 text-sm font-medium text-slate-600 hover:bg-slate-100">Clear filters</button><button type="button" onClick={reload} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-200 px-3 text-sm text-slate-600"><RefreshCw size={14} className={loading ? 'animate-spin' : ''} />Refresh</button></div>
      </section>

      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
        {loading ? <div className="p-6"><Loading label="Loading authorities..." /></div> : rows.length === 0 ? <div className="p-4"><EmptyState icon={UserRound} title="No authorities found" description="No authority accounts match the current search and filters." /></div> : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1000px] text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase tracking-wide text-slate-500"><tr><th className="px-4 py-3">Authority</th><th className="px-4 py-3">Email</th><th className="px-4 py-3">Department / Designation</th><th className="px-4 py-3">Jurisdiction</th><th className="px-4 py-3">Authority Type</th><th className="px-4 py-3">Status</th><th className="px-4 py-3">Created</th><th className="px-4 py-3">Actions</th></tr></thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.map((authority) => <tr key={authority.id} className="align-top hover:bg-slate-50/70">
                    <td className="px-4 py-3"><p className="font-semibold text-slate-900">{authority.full_name || '—'}</p><p className="mt-1 text-xs text-slate-500">{authority.employee_id ? `ID: ${authority.employee_id}` : 'Employee ID not set'}</p><p className="mt-0.5 text-xs text-slate-500">{authority.phone_number || 'Mobile not set'}</p></td>
                    <td className="px-4 py-3 text-slate-700">{authority.email || '—'}</td>
                    <td className="px-4 py-3"><p className="text-slate-800">{authority.department || '—'}</p><p className="mt-1 text-xs text-slate-500">{authority.designation || '—'}</p></td>
                    <td className="px-4 py-3 text-slate-700">{[authority.city, authority.district, authority.state].filter(Boolean).join(', ') || 'Not assigned'}</td>
                    <td className="px-4 py-3 text-slate-700">{authority.authority_type}</td>
                    <td className="px-4 py-3"><StatusBadge status={authority.approval_status} /></td>
                    <td className="px-4 py-3 whitespace-nowrap text-xs text-slate-600">{authority.created_at ? new Date(authority.created_at).toLocaleDateString() : '—'}</td>
                    <td className="relative px-4 py-3"><button type="button" aria-label={`Actions for ${authority.full_name || 'authority'}`} aria-expanded={openMenu === authority.id} onClick={() => setOpenMenu(openMenu === authority.id ? null : authority.id)} className="grid size-10 place-items-center rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-100"><MoreVertical size={18} /></button>
                      {openMenu === authority.id && <div className="absolute right-4 top-12 z-20 w-52 rounded-xl border border-slate-200 bg-white p-1.5 shadow-lg">
                        <button onClick={() => { setSelected(authority); setOpenMenu(null) }} className="flex min-h-10 w-full items-center gap-2 rounded-lg px-3 text-left text-sm hover:bg-slate-50"><Eye size={15} />View Details & Activity</button>
                        <button onClick={() => { setFormTarget(authority); setOpenMenu(null) }} className="flex min-h-10 w-full items-center gap-2 rounded-lg px-3 text-left text-sm hover:bg-slate-50"><UserRound size={15} />Edit Authority</button>
                        {authority.approval_status === 'pending_approval' && <>
                          <button onClick={() => void approve(authority)} className="flex min-h-10 w-full items-center gap-2 rounded-lg px-3 text-left text-sm text-emerald-700 hover:bg-emerald-50"><Check size={15} />Approve Account</button>
                          <button onClick={() => void reject(authority)} className="flex min-h-10 w-full items-center gap-2 rounded-lg px-3 text-left text-sm text-red-700 hover:bg-red-50"><ShieldOff size={15} />Reject Account</button>
                        </>}
                        {nextStatus(authority.approval_status) && <button onClick={() => { setConfirm({ authority, status: nextStatus(authority.approval_status)! }); setOpenMenu(null) }} className="flex min-h-10 w-full items-center gap-2 rounded-lg px-3 text-left text-sm hover:bg-slate-50"><ShieldOff size={15} />{authority.approval_status === 'active' ? 'Suspend Account' : 'Reactivate Account'}</button>}
                        <button onClick={() => void resetPassword(authority)} className="flex min-h-10 w-full items-center gap-2 rounded-lg px-3 text-left text-sm hover:bg-slate-50"><KeyRound size={15} />Reset Password</button>
                      </div>}
                    </td>
                  </tr>)}
                </tbody>
              </table>
            </div>
            <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-4 py-3">
              <p className="text-xs text-slate-500">Showing {count ? page * pageSize + 1 : 0}–{Math.min((page + 1) * pageSize, count)} of {count}</p>
              <div className="flex items-center gap-2"><button type="button" disabled={page === 0} onClick={() => setPage((value) => Math.max(0, value - 1))} className="grid size-10 place-items-center rounded-lg border border-slate-200 disabled:opacity-40" aria-label="Previous page"><ChevronLeft size={17} /></button><span className="px-2 text-xs text-slate-600">Page {page + 1} of {Math.max(1, Math.ceil(count / pageSize))}</span><button type="button" disabled={(page + 1) * pageSize >= count} onClick={() => setPage((value) => value + 1)} className="grid size-10 place-items-center rounded-lg border border-slate-200 disabled:opacity-40" aria-label="Next page"><ChevronRight size={17} /></button></div>
            </footer>
          </>
        )}
      </section>
      {formTarget !== undefined && token && <AuthorityFormDialog token={token} authority={formTarget} onClose={() => setFormTarget(undefined)} onSaved={saveMessage} />}
      {selected && token && <AuthorityDetailsDialog authority={selected} token={token} onClose={() => setSelected(null)} />}
      {confirm && <div className="fixed inset-0 z-[110] grid place-items-center bg-slate-950/50 p-4" role="alertdialog" aria-modal="true" aria-label="Confirm account status change"><div className="w-full max-w-md rounded-2xl bg-white p-5 shadow-xl"><h2 className="text-lg font-bold text-slate-950">Confirm status change</h2><p className="mt-2 text-sm text-slate-600">Change {confirm.authority.full_name || 'this authority'} to <strong>{STATUS_LABELS[confirm.status]}</strong>? Existing reports, investigations and history will be preserved.</p><div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end"><button onClick={() => setConfirm(null)} className="min-h-11 rounded-xl border border-slate-300 px-4 text-sm font-semibold text-slate-700">Cancel</button><button onClick={() => void actOnStatus()} className="min-h-11 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white">Confirm</button></div></div></div>}
    </div>
  )
}

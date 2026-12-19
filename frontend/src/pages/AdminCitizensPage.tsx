import { useCallback, useEffect, useState } from 'react'
import { Download, Search, Users, UserCheck, UserRoundX, UserPlus, Eye, Pencil, Shield, ShieldCheck, KeyRound, X, Clock3, FileText } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'
import { getErrorMessage } from '../services/api'
import { changeCitizenStatus, editCitizen, exportCitizens, getCitizen, getCitizenActivity, getCitizenStatistics, getCitizens } from '../services/citizens'
import type { Citizen, CitizenComplaint, CitizenFilters } from '../services/citizens'
import { ErrorState } from '../components/ErrorState'
import { EmptyState } from '../components/EmptyState'

const dateLabel = (value?: string | null) => value ? new Date(value).toLocaleDateString() : '—'
const timeLabel = (value?: string | null) => value ? new Date(value).toLocaleString() : '—'
const pill = (status: string) => status === 'active'
  ? 'bg-emerald-50 text-emerald-700 ring-emerald-200'
  : 'bg-rose-50 text-rose-700 ring-rose-200'

export function AdminCitizensPage() {
  const { session } = useAuth()
  const token = session?.access_token ?? ''
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('all')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [sort, setSort] = useState<'name' | 'registered'>('registered')
  const [direction, setDirection] = useState<'asc' | 'desc'>('desc')
  const [page, setPage] = useState(0)
  const [citizens, setCitizens] = useState<Citizen[]>([])
  const [total, setTotal] = useState(0)
  const [stats, setStats] = useState<Awaited<ReturnType<typeof getCitizenStatistics>> | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<Citizen | null>(null)
  const [activities, setActivities] = useState<Awaited<ReturnType<typeof getCitizenActivity>>>([])
  const [editOpen, setEditOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  const [editName, setEditName] = useState('')
  const [editPhone, setEditPhone] = useState('')
  const filters: CitizenFilters = { search: search || undefined, account_status: status, registered_from: from || undefined, registered_to: to || undefined, sort, direction, offset: page * 10, limit: 10 }
  const load = useCallback(async () => {
    if (!token) return
    setLoading(true); setError('')
    try {
      const [records, summary] = await Promise.all([getCitizens(token, filters), getCitizenStatistics(token)])
      setCitizens(records.citizens); setTotal(records.total); setStats(summary)
    } catch (err) { setError(getErrorMessage(err, 'Could not load citizen records.')) }
    finally { setLoading(false) }
  }, [token, search, status, from, to, sort, direction, page])

  useEffect(() => { const timer = window.setTimeout(() => void load(), 250); return () => window.clearTimeout(timer) }, [load])

  async function openProfile(citizen: Citizen) {
    setSelected(citizen); setMessage(''); setActivities([])
    try {
      const [details, history] = await Promise.all([getCitizen(token, citizen.id), getCitizenActivity(token, citizen.id)])
      setSelected(details); setActivities(history)
    } catch (err) { setMessage(getErrorMessage(err, 'Could not load citizen details.')) }
  }

  async function saveProfile() {
    if (!selected) return
    setSaving(true); setMessage('')
    try { await editCitizen(token, selected.id, { full_name: editName.trim(), phone_number: editPhone.trim() }); setEditOpen(false); setMessage('Citizen profile updated.'); await load(); await openProfile(selected) }
    catch (err) { setMessage(getErrorMessage(err, 'Could not update profile.')) }
    finally { setSaving(false) }
  }

  async function setAccountStatus(citizen: Citizen) {
    const next = citizen.account_status === 'active' ? 'suspended' : 'active'
    const explanation = next === 'suspended' ? window.prompt('Enter a reason for suspension (required):') : window.confirm('Reactivate this citizen account?') ? '' : null
    if (explanation === null || (next === 'suspended' && !explanation.trim())) return
    if (next === 'suspended' && !window.confirm(`Suspend ${citizen.full_name || citizen.email}? They will lose access immediately.`)) return
    setMessage('')
    try { await changeCitizenStatus(token, citizen.id, next, explanation || undefined); setMessage(`Account ${next === 'active' ? 'reactivated' : 'suspended'}.`); await load(); if (selected?.id === citizen.id) await openProfile({ ...citizen, account_status: next }) }
    catch (err) { setMessage(getErrorMessage(err, 'Could not update account status.')) }
  }

  async function sendReset(citizen: Citizen) {
    if (!window.confirm(`Send a secure password reset email to ${citizen.email}?`)) return
    try { const { resetCitizenPassword } = await import('../services/citizens'); await resetCitizenPassword(token, citizen.id); setMessage('Password reset email sent.'); await openProfile(citizen) }
    catch (err) { setMessage(getErrorMessage(err, 'Could not send the password reset email.')) }
  }

  async function downloadCsv() {
    try { const blob = await exportCitizens(token, filters); const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = 'roadsage-citizens.csv'; link.click(); URL.revokeObjectURL(url) }
    catch (err) { setError(getErrorMessage(err, 'Could not export citizen records.')) }
  }

  const cards = [
    { label: 'Total Citizens', value: stats?.total_citizens, icon: Users, color: 'text-blue-700 bg-blue-50' },
    { label: 'Active Citizens', value: stats?.active_citizens, icon: UserCheck, color: 'text-emerald-700 bg-emerald-50' },
    { label: 'Suspended Citizens', value: stats?.suspended_citizens, icon: UserRoundX, color: 'text-rose-700 bg-rose-50' },
    { label: 'New Registrations', value: stats?.new_registrations, icon: UserPlus, color: 'text-violet-700 bg-violet-50' },
  ]

  return <div className="space-y-6">
    <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div><p className="text-sm font-medium text-blue-700">Administration</p><h1 className="mt-1 text-2xl font-bold text-slate-950">Citizen Management</h1><p className="mt-1 text-sm text-slate-600">Manage registered citizens and monitor their account activity.</p></div>
      <button onClick={() => void downloadCsv()} className="inline-flex min-h-11 items-center justify-center gap-2 rounded-xl bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800"><Download size={17} /> Export Citizens</button>
    </div>
    {message && <div role="status" className="flex items-center justify-between rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-800">{message}<button onClick={() => setMessage('')} aria-label="Dismiss"><X size={16} /></button></div>}
    {error && <ErrorState message={error} />}
    <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{cards.map(({ label, value, icon: Icon, color }) => <article key={label} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm"><div className="flex items-center justify-between"><p className="text-sm font-medium text-slate-600">{label}</p><span className={`grid size-10 place-items-center rounded-xl ${color}`}><Icon size={19} /></span></div><p className="mt-4 text-3xl font-bold text-slate-950">{value === undefined ? '—' : value.toLocaleString()}</p></article>)}</section>
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-5">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
        <label className="relative sm:col-span-2"><Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={17} /><input value={search} onChange={e => { setSearch(e.target.value); setPage(0) }} placeholder="Search name, email, mobile" className="min-h-11 w-full rounded-xl border border-slate-300 pl-10 pr-3 text-sm outline-none focus:border-blue-600" /></label>
        <select aria-label="Account status" value={status} onChange={e => { setStatus(e.target.value); setPage(0) }} className="min-h-11 rounded-xl border border-slate-300 px-3 text-sm"><option value="all">All statuses</option><option value="active">Active</option><option value="suspended">Suspended</option></select>
        <input aria-label="Registered from" type="date" value={from} onChange={e => { setFrom(e.target.value); setPage(0) }} className="min-h-11 min-w-0 rounded-xl border border-slate-300 px-3 text-sm" />
        <input aria-label="Registered to" type="date" value={to} onChange={e => { setTo(e.target.value); setPage(0) }} className="min-h-11 min-w-0 rounded-xl border border-slate-300 px-3 text-sm" />
        <div className="flex gap-2"><select aria-label="Sort by" value={sort} onChange={e => setSort(e.target.value as 'name'|'registered')} className="min-h-11 min-w-0 flex-1 rounded-xl border border-slate-300 px-2 text-sm"><option value="registered">Registration</option><option value="name">Name</option></select><button aria-label="Toggle sort direction" onClick={() => setDirection(direction === 'asc' ? 'desc' : 'asc')} className="min-h-11 rounded-xl border border-slate-300 px-3 text-sm">{direction === 'asc' ? '↑' : '↓'}</button></div>
      </div>
      <div className="mt-5 overflow-hidden rounded-xl border border-slate-200">
        <div className="hidden overflow-x-auto md:block"><table className="w-full min-w-[1050px] text-left text-sm"><thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500"><tr>{['Citizen','Email','Mobile Number','Total Reports','Resolved','Status','Registered','Last Login','Actions'].map(x => <th key={x} className="px-4 py-3 font-semibold">{x}</th>)}</tr></thead><tbody className="divide-y divide-slate-100">{loading ? <tr><td colSpan={9} className="px-4 py-12 text-center text-slate-500"><span className="inline-block size-5 animate-spin rounded-full border-2 border-blue-600 border-r-transparent" /> <span className="ml-2">Loading citizens…</span></td></tr> : citizens.length === 0 ? <tr><td colSpan={9} className="px-4 py-12"><EmptyState icon={Users} title="No citizens found" description="Try changing your search or filters." /></td></tr> : citizens.map(c => <tr key={c.id} className="hover:bg-slate-50"><td className="px-4 py-3"><button onClick={() => void openProfile(c)} className="flex items-center gap-3 text-left font-semibold text-slate-900"><img src={c.profile_image_url || `https://ui-avatars.com/api/?name=${encodeURIComponent(c.full_name || 'Citizen')}&background=e2e8f0&color=334155`} alt="" className="size-9 rounded-full object-cover" /><span>{c.full_name || 'Name unavailable'}</span></button></td><td className="px-4 py-3 text-slate-600">{c.email || '—'}</td><td className="px-4 py-3 text-slate-600">{c.phone_number || '—'}</td><td className="px-4 py-3">{c.total_reports ?? 0}</td><td className="px-4 py-3">{c.resolved_reports ?? 0}</td><td className="px-4 py-3"><span className={`rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${pill(c.account_status || 'active')}`}>{c.account_status || 'active'}</span></td><td className="px-4 py-3 text-slate-600">{dateLabel(c.created_at)}</td><td className="px-4 py-3 text-slate-600">{dateLabel(c.last_login_at)}</td><td className="px-4 py-3"><div className="flex gap-1"><button title="View profile" onClick={() => void openProfile(c)} className="rounded-lg p-2 text-slate-600 hover:bg-blue-50 hover:text-blue-700"><Eye size={17} /></button><button title={c.account_status === 'active' ? 'Suspend' : 'Reactivate'} onClick={() => void setAccountStatus(c)} className="rounded-lg p-2 text-slate-600 hover:bg-blue-50 hover:text-blue-700">{c.account_status === 'active' ? <Shield size={17} /> : <ShieldCheck size={17} />}</button></div></td></tr>)}</tbody></table></div>
        <div className="divide-y divide-slate-100 md:hidden">{loading ? <div className="p-8 text-center text-sm text-slate-500">Loading citizens…</div> : citizens.length === 0 ? <div className="p-8"><EmptyState icon={Users} title="No citizens found" description="Try changing your search or filters." /></div> : citizens.map(c => <article key={c.id} className="p-4"><div className="flex items-start gap-3"><img src={c.profile_image_url || `https://ui-avatars.com/api/?name=${encodeURIComponent(c.full_name || 'Citizen')}&background=e2e8f0&color=334155`} alt="" className="size-11 rounded-full object-cover" /><div className="min-w-0 flex-1"><div className="flex justify-between gap-2"><button onClick={() => void openProfile(c)} className="truncate text-left font-semibold text-slate-900">{c.full_name || 'Name unavailable'}</button><span className={`shrink-0 rounded-full px-2 py-1 text-xs font-semibold ${pill(c.account_status || 'active')}`}>{c.account_status || 'active'}</span></div><p className="mt-1 truncate text-sm text-slate-600">{c.email}</p><p className="text-sm text-slate-500">{c.phone_number || 'No mobile number'}</p><p className="mt-2 text-xs text-slate-500">{c.total_reports ?? 0} reports · Registered {dateLabel(c.created_at)}</p></div></div><div className="mt-3 flex gap-2"><button onClick={() => void openProfile(c)} className="min-h-10 flex-1 rounded-lg border border-slate-300 text-sm font-medium">View profile</button><button onClick={() => void setAccountStatus(c)} className="min-h-10 flex-1 rounded-lg border border-slate-300 text-sm font-medium">{c.account_status === 'active' ? 'Suspend' : 'Reactivate'}</button></div></article>)}</div>
      </div>
      <div className="mt-4 flex items-center justify-between gap-3 text-sm text-slate-600"><span>{total === 0 ? '0 citizens' : `${page * 10 + 1}–${Math.min((page + 1) * 10, total)} of ${total}`}</span><div className="flex gap-2"><button disabled={page === 0 || loading} onClick={() => setPage(p => p - 1)} className="min-h-10 rounded-lg border border-slate-300 px-3 disabled:opacity-40">Previous</button><button disabled={(page + 1) * 10 >= total || loading} onClick={() => setPage(p => p + 1)} className="min-h-10 rounded-lg border border-slate-300 px-3 disabled:opacity-40">Next</button></div></div>
    </section>
    {stats && <section className="grid gap-5 lg:grid-cols-2"><article className="rounded-2xl border border-slate-200 bg-white p-5"><h2 className="font-semibold text-slate-900">Registrations over time</h2><div className="mt-4 space-y-3">{stats.registrations_over_time.slice(-6).map(item => <div key={item.month} className="grid grid-cols-[5rem_1fr_2rem] items-center gap-3 text-sm"><span className="text-slate-500">{item.month}</span><div className="h-2 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-blue-600" style={{ width: `${Math.max(4, item.count / Math.max(1, ...stats.registrations_over_time.map(row => row.count)) * 100)}%` }} /></div><span className="text-right font-medium">{item.count}</span></div>)}{stats.registrations_over_time.length === 0 && <p className="text-sm text-slate-500">No registration history yet.</p>}</div></article><article className="rounded-2xl border border-slate-200 bg-white p-5"><h2 className="font-semibold text-slate-900">Citizen complaint activity</h2><p className="mt-3 text-3xl font-bold text-slate-950">{stats.complaints_by_citizens.toLocaleString()}</p><p className="mt-1 text-sm text-slate-500">Complaints submitted by registered citizens</p><p className="mt-4 text-xs text-slate-500">Complaint counts describe reporting activity and do not indicate fault or reliability.</p></article></section>}
    {selected && <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40" role="presentation" onMouseDown={e => { if (e.target === e.currentTarget) setSelected(null) }}><aside role="dialog" aria-modal="true" aria-label="Citizen profile" className="h-full w-full max-w-2xl overflow-y-auto bg-slate-50 shadow-2xl"><header className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200 bg-white px-5 py-4"><div><p className="text-xs font-medium uppercase tracking-wide text-blue-700">Citizen profile</p><h2 className="font-bold text-slate-950">{selected.full_name || selected.email}</h2></div><button onClick={() => setSelected(null)} aria-label="Close profile" className="grid size-10 place-items-center rounded-xl border border-slate-200"><X size={18} /></button></header><div className="space-y-5 p-4 sm:p-6">{message && <div role="status" className="rounded-xl bg-blue-50 p-3 text-sm text-blue-800">{message}</div>}<section className="rounded-2xl border border-slate-200 bg-white p-5"><div className="flex flex-wrap items-center gap-4"><img src={selected.profile_image_url || `https://ui-avatars.com/api/?name=${encodeURIComponent(selected.full_name || 'Citizen')}&background=e2e8f0&color=334155`} alt="" className="size-16 rounded-full object-cover"/><div className="min-w-0 flex-1"><h3 className="text-lg font-bold text-slate-950">{selected.full_name}</h3><p className="break-all text-sm text-slate-600">{selected.email}</p><span className={`mt-2 inline-block rounded-full px-2.5 py-1 text-xs font-semibold ${pill(selected.account_status || 'active')}`}>{selected.account_status || 'active'}</span></div></div><div className="mt-5 grid gap-3 text-sm sm:grid-cols-2"><p><span className="text-slate-500">Citizen ID</span><br/><span className="break-all font-medium">{selected.id}</span></p><p><span className="text-slate-500">Mobile</span><br/><span className="font-medium">{selected.phone_number || '—'}</span></p><p><span className="text-slate-500">Registered</span><br/><span className="font-medium">{timeLabel(selected.created_at)}</span></p><p><span className="text-slate-500">Last login</span><br/><span className="font-medium">{timeLabel(selected.last_login_at)}</span></p><p><span className="text-slate-500">Last updated</span><br/><span className="font-medium">{timeLabel(selected.updated_at)}</span></p></div><div className="mt-5 flex flex-wrap gap-2"><button onClick={() => { setEditName(selected.full_name || ''); setEditPhone(selected.phone_number || ''); setEditOpen(true) }} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-300 px-3 text-sm font-medium"><Pencil size={15}/> Edit</button><button onClick={() => void setAccountStatus(selected)} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-300 px-3 text-sm font-medium">{selected.account_status === 'active' ? <Shield size={15}/> : <ShieldCheck size={15}/>} {selected.account_status === 'active' ? 'Suspend' : 'Reactivate'}</button><button onClick={() => void sendReset(selected)} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-slate-300 px-3 text-sm font-medium"><KeyRound size={15}/> Reset password</button></div></section>
      <section className="grid grid-cols-2 gap-3 sm:grid-cols-5">{[['Total',selected.complaint_counts?.total],['Pending',selected.complaint_counts?.pending],['Review',selected.complaint_counts?.under_review],['Resolved',selected.complaint_counts?.resolved],['Rejected',selected.complaint_counts?.rejected]].map(([label,value])=><div key={label} className="rounded-xl border border-slate-200 bg-white p-3"><p className="text-xs text-slate-500">{label}</p><p className="mt-1 text-xl font-bold">{value ?? '—'}</p></div>)}</section>
      <section className="rounded-2xl border border-slate-200 bg-white p-5"><h3 className="flex items-center gap-2 font-semibold"><FileText size={17}/> Recent complaints</h3><p className="mt-1 text-xs text-slate-500">{selected.evidence_count ?? 0} evidence files submitted</p><div className="mt-4 space-y-3">{(selected.recent_complaints || []).length === 0 ? <p className="text-sm text-slate-500">No complaints submitted.</p> : selected.recent_complaints?.map((complaint: CitizenComplaint) => <div key={complaint.id} className="rounded-xl border border-slate-200 p-3"><a href={`/admin/reports/${complaint.id}`} className="font-semibold text-blue-700 hover:underline">{complaint.title}</a><p className="mt-1 text-sm text-slate-600">{complaint.category} · {complaint.severity} · {complaint.status.replaceAll('_',' ')}</p><p className="mt-1 text-xs text-slate-500">{complaint.road_name || complaint.address || 'Location unavailable'} · {dateLabel(complaint.created_at)}</p></div>)}</div></section>
      <section className="rounded-2xl border border-slate-200 bg-white p-5"><h3 className="flex items-center gap-2 font-semibold"><Clock3 size={17}/> Activity history</h3><div className="mt-4 space-y-3">{activities.length === 0 ? <p className="text-sm text-slate-500">No recorded activity yet.</p> : activities.map(item => <div key={item.id} className="border-l-2 border-blue-200 pl-3"><p className="text-sm font-medium text-slate-800">{item.description}</p><p className="text-xs text-slate-500">{timeLabel(item.created_at)}{item.actor?.full_name ? ` · ${item.actor.full_name}` : ''}</p></div>)}</div></section></div></aside></div>}
    {editOpen && selected && <div className="fixed inset-0 z-[60] grid place-items-center bg-slate-950/50 p-4"><section role="dialog" aria-modal="true" aria-labelledby="edit-heading" className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl"><div className="flex items-start justify-between"><div><h2 id="edit-heading" className="text-lg font-bold">Edit citizen</h2><p className="mt-1 text-sm text-slate-500">Update profile details.</p></div><button onClick={() => setEditOpen(false)} aria-label="Close edit dialog"><X size={18}/></button></div><label className="mt-5 block text-sm font-medium">Full name<input value={editName} onChange={e=>setEditName(e.target.value)} minLength={2} maxLength={200} className="mt-1 min-h-11 w-full rounded-lg border border-slate-300 px-3" /></label><label className="mt-4 block text-sm font-medium">Mobile number<input value={editPhone} onChange={e=>setEditPhone(e.target.value)} maxLength={30} className="mt-1 min-h-11 w-full rounded-lg border border-slate-300 px-3" /></label><div className="mt-6 flex justify-end gap-2"><button onClick={()=>setEditOpen(false)} className="min-h-10 rounded-lg border border-slate-300 px-4">Cancel</button><button disabled={saving || editName.trim().length<2} onClick={()=>void saveProfile()} className="min-h-10 rounded-lg bg-blue-700 px-4 font-semibold text-white disabled:opacity-50">{saving?'Saving…':'Save changes'}</button></div></section></div>}
  </div>
}

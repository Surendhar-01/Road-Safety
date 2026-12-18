import { useEffect, useState } from 'react'
import { AtSign, CheckCircle2, Mail, Phone, ShieldCheck, UserRound } from 'lucide-react'
import { api, getErrorMessage } from '../services/api'
import { useAuth } from '../hooks/useAuth'
import { ErrorState } from '../components/ErrorState'

export function ProfilePage() {
  const { profile, session, refreshProfile } = useAuth()
  const [fullName, setFullName] = useState(profile?.full_name ?? '')
  const [phoneNumber, setPhoneNumber] = useState(profile?.phone_number ?? '')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    setFullName(profile?.full_name ?? '')
    setPhoneNumber(profile?.phone_number ?? '')
  }, [profile])

  const displayName = profile?.full_name || 'RoadSage User'
  const initials = displayName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join('')
  const roleLabel =
    profile?.role === 'admin'
      ? 'Administrator'
      : profile?.role === 'authority'
        ? 'Authority officer'
        : 'Citizen'

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setError('')
    setMessage('')
    if (!session || !profile) return setError('Profile is unavailable.')
    const trimmedName = fullName.trim()
    if (trimmedName.length < 2) return setError('Enter your full name (at least 2 characters).')
    const trimmedPhone = phoneNumber.trim()
    if (trimmedPhone.length < 7) return setError('Enter a valid mobile number.')
    setSaving(true)
    try {
      await api.patch(
        '/api/v1/auth/profile',
        { full_name: trimmedName, phone_number: trimmedPhone },
        { headers: { Authorization: `Bearer ${session.access_token}` } },
      )
      await refreshProfile()
      setMessage('Profile updated.')
    } catch (updateError: unknown) {
      setError(getErrorMessage(updateError, 'Could not update your profile.'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="mx-auto max-w-5xl space-y-5">
      <section className="overflow-hidden rounded-3xl border border-slate-200 bg-white shadow-sm">
        <div className="relative h-28 bg-gradient-to-r from-blue-700 via-blue-600 to-cyan-500 px-6 py-5 text-white sm:h-32 sm:px-8">
          <div className="absolute inset-0 opacity-20" style={{ backgroundImage: 'radial-gradient(circle at 20% 20%, white 1px, transparent 1px), radial-gradient(circle at 80% 40%, white 1px, transparent 1px)', backgroundSize: '28px 28px' }} />
          <div className="relative">
            <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-100">RoadSage account</p>
            <h1 className="mt-1 text-xl font-bold sm:text-2xl">Profile</h1>
            <p className="mt-1 hidden text-sm text-blue-100 sm:block">Manage your personal and contact information</p>
          </div>
          <span className="absolute right-5 top-5 hidden items-center gap-2 rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-xs font-semibold backdrop-blur sm:flex">
            <CheckCircle2 size={14} /> Active account
          </span>
        </div>
        <div className="flex flex-col gap-3 px-5 pb-5 sm:flex-row sm:items-end sm:px-7">
          <span className="-mt-9 grid size-20 shrink-0 place-items-center overflow-hidden rounded-2xl border-4 border-white bg-slate-900 text-xl font-bold text-white shadow-lg sm:size-24 sm:-mt-12 sm:text-2xl">
            {profile?.profile_image_url ? (
              <img src={profile.profile_image_url} alt={displayName} className="h-full w-full object-cover" />
            ) : (
              initials || <UserRound size={32} />
            )}
          </span>
          <div className="min-w-0 flex-1 pb-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-xl font-bold text-slate-950 sm:text-2xl">{displayName}</p>
            </div>
            <p className="mt-1 flex items-center gap-1.5 text-sm text-slate-500"><ShieldCheck size={15} /> {roleLabel}</p>
          </div>
        </div>
      </section>

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_280px]">
        <form onSubmit={submit} className="space-y-5 rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
          <div>
            <p className="text-xs font-bold uppercase tracking-wider text-blue-700">Account settings</p>
            <h2 className="mt-1 text-xl font-bold text-slate-950">Personal information</h2>
            <p className="mt-1 text-sm text-slate-500">Keep your profile details accurate for authority communication.</p>
          </div>
          {error && <ErrorState message={error} />}
          {message && <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm font-medium text-emerald-700"><CheckCircle2 size={17} /> {message}</div>}
          <div className="grid gap-5 sm:grid-cols-2">
            <div>
              <label className="mb-2 block text-sm font-semibold text-slate-700" htmlFor="profileName">Full name</label>
              <div className="relative"><UserRound size={17} className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400" /><input id="profileName" maxLength={200} className="min-h-12 w-full rounded-xl border border-slate-300 pl-11 pr-4 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100" value={fullName} onChange={(event) => setFullName(event.target.value)} /></div>
            </div>
            <div>
              <label className="mb-2 block text-sm font-semibold text-slate-700" htmlFor="profilePhone">Mobile number</label>
              <div className="relative"><Phone size={17} className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400" /><input id="profilePhone" type="tel" maxLength={30} className="min-h-12 w-full rounded-xl border border-slate-300 pl-11 pr-4 focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-100" value={phoneNumber} onChange={(event) => setPhoneNumber(event.target.value)} /></div>
            </div>
          </div>
          <div>
            <label className="mb-2 block text-sm font-semibold text-slate-700" htmlFor="profileEmail">Email address</label>
            <div className="relative"><Mail size={17} className="absolute left-4 top-1/2 -translate-y-1/2 text-slate-400" /><input id="profileEmail" disabled className="min-h-12 w-full rounded-xl border border-slate-200 bg-slate-50 pl-11 pr-4 text-slate-500" value={profile?.email ?? ''} /><span className="absolute right-4 top-1/2 -translate-y-1/2 rounded-md border border-slate-200 bg-white px-2 py-1 text-[10px] font-bold uppercase text-slate-400">Verified</span></div>
          </div>
          <div className="flex justify-end border-t border-slate-100 pt-5">
            <button type="submit" disabled={saving} className="min-h-12 rounded-xl bg-blue-600 px-6 font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:opacity-60">{saving ? 'Saving changes...' : 'Save changes'}</button>
          </div>
        </form>

        <aside className="space-y-4">
          <div className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm">
            <p className="text-xs font-bold uppercase tracking-wider text-slate-400">Account details</p>
            <dl className="mt-4 space-y-4">
              <div><dt className="flex items-center gap-2 text-xs text-slate-500"><ShieldCheck size={14} /> Role</dt><dd className="mt-1 font-semibold text-slate-900">{roleLabel}</dd></div>
              <div><dt className="flex items-center gap-2 text-xs text-slate-500"><AtSign size={14} /> Email</dt><dd className="mt-1 break-all text-sm font-medium text-slate-900">{profile?.email || 'Not available'}</dd></div>
              <div><dt className="flex items-center gap-2 text-xs text-slate-500"><CheckCircle2 size={14} /> Status</dt><dd className="mt-1 font-semibold text-emerald-700">Active</dd></div>
            </dl>
          </div>
        </aside>
      </div>
    </div>
  )
}

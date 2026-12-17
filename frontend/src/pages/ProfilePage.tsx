import { useState } from 'react'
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
    <form onSubmit={submit} className="max-w-xl space-y-5 rounded-2xl border border-slate-200 bg-white p-5 sm:p-6">
      <h1 className="text-2xl font-bold text-slate-950">Profile</h1>
      {error && <ErrorState message={error} />}
      {message && <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-700">{message}</div>}
      <div><label className="mb-2 block text-sm font-semibold" htmlFor="profileName">Full name</label><input id="profileName" maxLength={200} className="min-h-12 w-full rounded-xl border border-slate-300 px-4" value={fullName} onChange={(event) => setFullName(event.target.value)} /></div>
      <div><label className="mb-2 block text-sm font-semibold" htmlFor="profilePhone">Mobile number</label><input id="profilePhone" type="tel" maxLength={30} className="min-h-12 w-full rounded-xl border border-slate-300 px-4" value={phoneNumber} onChange={(event) => setPhoneNumber(event.target.value)} /></div>
      <div><label className="mb-2 block text-sm font-semibold">Email</label><input disabled className="min-h-12 w-full rounded-xl border border-slate-200 bg-slate-100 px-4 text-slate-500" value={profile?.email ?? ''} /></div>
      <button type="submit" disabled={saving} className="min-h-12 rounded-xl bg-blue-600 px-5 font-semibold text-white disabled:opacity-60">{saving ? 'Saving...' : 'Save changes'}</button>
    </form>
  )
}

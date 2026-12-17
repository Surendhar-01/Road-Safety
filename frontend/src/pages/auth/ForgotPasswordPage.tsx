import { useState } from 'react'
import { Link } from 'react-router-dom'
import { supabase } from '../../services/supabase'
import { ErrorState } from '../../components/ErrorState'

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setError('')
    setMessage('')
    if (!supabase) return setError('Supabase is not configured.')
    const { error: authError } = await supabase.auth.resetPasswordForEmail(email, {
      redirectTo: `${window.location.origin}/reset-password`,
    })
    if (authError) return setError(authError.message)
    setMessage('If the email exists, a password reset link has been sent.')
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      <h1 className="text-2xl font-bold text-slate-950">Reset password</h1>
      {error && <ErrorState message={error} />}
      {message && <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-700">{message}</div>}
      <div><label className="mb-2 block text-sm font-semibold" htmlFor="forgotEmail">Email</label><input id="forgotEmail" type="email" required className="min-h-12 w-full rounded-xl border border-slate-300 px-4" value={email} onChange={(event) => setEmail(event.target.value)} /></div>
      <button type="submit" className="min-h-12 w-full rounded-xl bg-blue-600 px-4 font-semibold text-white">Send reset link</button>
      <Link to="/login" className="block text-center text-sm font-semibold text-blue-700">Back to login</Link>
    </form>
  )
}

import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { supabase } from '../../services/supabase'
import { ErrorState } from '../../components/ErrorState'

export function ResetPasswordPage() {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const navigate = useNavigate()

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setError('')
    if (!supabase) return setError('Supabase is not configured.')
    if (password.length < 8) return setError('Use at least 8 characters.')
    const { error: authError } = await supabase.auth.updateUser({ password })
    if (authError) return setError(authError.message)
    navigate('/login')
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      <h1 className="text-2xl font-bold text-slate-950">Choose a new password</h1>
      {error && <ErrorState message={error} />}
      <input type="password" required autoComplete="new-password" placeholder="New password" className="min-h-12 w-full rounded-xl border border-slate-300 px-4" value={password} onChange={(event) => setPassword(event.target.value)} />
      <button type="submit" className="min-h-12 w-full rounded-xl bg-blue-600 px-4 font-semibold text-white">Update password</button>
      <Link to="/login" className="block text-center text-sm font-semibold text-blue-700">Back to login</Link>
    </form>
  )
}

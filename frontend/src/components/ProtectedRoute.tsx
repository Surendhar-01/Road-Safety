import { useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../hooks/useAuth'
import { Loading } from './Loading'
import { api, getErrorMessage } from '../services/api'
import { ErrorState } from './ErrorState'

interface VerifyResult {
  key: string
  status: 'verified' | 'failed'
  error?: string
}

export function ProtectedRoute({ role }: { role: 'citizen' | 'authority' | 'admin' }) {
  const { session, profile, loading, profileLoading, profileError, refreshProfile } = useAuth()
  const location = useLocation()
  const [verifyResult, setVerifyResult] = useState<VerifyResult | null>(null)
  const [verifyAttempt, setVerifyAttempt] = useState(0)

  const roleAllowed = profile?.role === role
  const authorityApproved =
    role !== 'authority' || profile?.authority_approval_status === 'approved'
  const shouldVerify = Boolean(session && profile && roleAllowed && authorityApproved)
  const verifyKey = shouldVerify ? `${session?.user.id}:${role}:${verifyAttempt}` : ''

  useEffect(() => {
    if (!shouldVerify || !session) return
    let cancelled = false
    const key = `${session.user.id}:${role}:${verifyAttempt}`
    api
      .post(
        '/api/v1/roles/verify',
        { selected_role: role },
        {
          headers: { Authorization: `Bearer ${session.access_token}` },
          timeout: 8000,
        },
      )
      .then(() => {
        if (!cancelled) setVerifyResult({ key, status: 'verified' })
      })
      .catch((requestError: unknown) => {
        if (!cancelled) {
          setVerifyResult({
            key,
            status: 'failed',
            error: getErrorMessage(requestError, 'Could not verify your role with the server.'),
          })
        }
      })
    return () => {
      cancelled = true
    }
  }, [shouldVerify, session, role, verifyAttempt])

  if (loading) return <Loading label="Checking your session..." />
  if (!session) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  if (profileLoading && !profile) return <Loading label="Loading profile..." />
  if (profileError) {
    return (
      <main className="grid min-h-svh place-items-center bg-slate-50 p-5">
        <div className="w-full max-w-lg space-y-4">
          <ErrorState message={profileError} />
          <button
            type="button"
            onClick={() => void refreshProfile()}
            className="min-h-12 w-full rounded-xl border border-blue-600 px-4 font-semibold text-blue-700"
          >
            Retry profile loading
          </button>
        </div>
      </main>
    )
  }
  if (!profile) return <Loading label="Loading profile..." />

  if (role === 'citizen' && profile.account_status === 'suspended') {
    return (
      <main className="grid min-h-svh place-items-center bg-slate-50 p-5">
        <div className="w-full max-w-lg rounded-2xl border border-rose-200 bg-white p-6 shadow-sm">
          <ErrorState message="Your account is suspended. You cannot access citizen services. Contact RoadSage support for help." />
          <button onClick={() => window.location.assign('/login')} className="mt-4 min-h-12 w-full rounded-xl border border-slate-300 font-semibold text-slate-700">Back to login</button>
        </div>
      </main>
    )
  }

  if (!roleAllowed || !authorityApproved) {
    if (role === 'authority' && !authorityApproved && profile.role === 'authority') {
      return (
        <main className="grid min-h-svh place-items-center bg-slate-50 p-5">
          <div className="w-full max-w-lg space-y-4">
            <ErrorState message="Authority account approval is pending or was rejected." />
            <button
              type="button"
              onClick={() => window.location.assign('/login/authority')}
              className="min-h-12 w-full rounded-xl border border-blue-600 px-4 font-semibold text-blue-700"
            >
              Back to authority login
            </button>
          </div>
        </main>
      )
    }
    const dashboard =
      profile.role === 'authority'
        ? '/authority/dashboard'
        : profile.role === 'admin'
          ? '/admin/dashboard'
          : '/citizen/dashboard'
    return <Navigate to={dashboard} replace />
  }

  const currentResult = verifyResult?.key === verifyKey ? verifyResult : null
  if (!currentResult) return <Loading label="Verifying your role..." />
  if (currentResult.status === 'failed') {
    return (
      <main className="grid min-h-svh place-items-center bg-slate-50 p-5">
        <div className="w-full max-w-lg space-y-4">
          <ErrorState message={currentResult.error ?? 'Could not verify your role.'} />
          <button
            type="button"
            onClick={() => setVerifyAttempt((attempt) => attempt + 1)}
            className="min-h-12 w-full rounded-xl border border-blue-600 px-4 font-semibold text-blue-700"
          >
            Retry verification
          </button>
          <button
            type="button"
            onClick={() => window.location.assign('/login')}
            className="min-h-12 w-full rounded-xl border border-slate-300 px-4 font-semibold text-slate-700"
          >
            Back to login
          </button>
        </div>
      </main>
    )
  }

  return <Outlet />
}

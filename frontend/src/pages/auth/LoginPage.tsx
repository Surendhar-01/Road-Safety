import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import { Eye, EyeOff, ShieldCheck, UserRound, Crown } from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { setRememberSession, supabase } from '../../services/supabase'
import { api, getErrorMessage } from '../../services/api'
import { ErrorState } from '../../components/ErrorState'

const schema = z.object({
  email: z.email('Enter a valid email'),
  password: z.string().min(1, 'Password is required'),
  remember: z.boolean(),
})
type FormValues = z.infer<typeof schema>
type LoginRole = 'citizen' | 'authority' | 'admin'

const roleDetails = {
  citizen: {
    title: 'Citizen Login',
    description: 'Sign in to submit and track road-safety reports.',
    icon: UserRound,
  },
  authority: {
    title: 'Authority Login',
    description: 'Sign in to review and investigate approved road risks.',
    icon: ShieldCheck,
  },
  admin: {
    title: 'Admin Login',
    description: 'Sign in to manage approved users and system operations.',
    icon: Crown,
  },
}

export function LoginPage() {
  const { role } = useParams()
  const navigate = useNavigate()
  const [showPassword, setShowPassword] = useState(false)
  const [errorState, setErrorState] = useState<{ role: string | undefined; message: string } | null>(null)
  const selectedRole = role as LoginRole | undefined
  const error = errorState && errorState.role === role ? errorState.message : ''
  const setError = (message: string) => setErrorState(message ? { role, message } : null)

  const { register, handleSubmit, formState: { errors, isSubmitting }, setValue } =
    useForm<FormValues>({
      resolver: zodResolver(schema),
      defaultValues: { remember: true },
    })

  if (!selectedRole || !(selectedRole in roleDetails)) {
    return (
      <div className="space-y-5">
        <div>
          <h1 className="text-2xl font-bold text-slate-950">Choose your login</h1>
          <p className="mt-1 text-sm text-slate-500">Select the account role you are authorized to use.</p>
        </div>
        <div className="space-y-3">
          {(Object.keys(roleDetails) as LoginRole[]).map((item) => {
            const details = roleDetails[item]
            const Icon = details.icon
            return (
              <Link
                key={item}
                to={`/login/${item}`}
                className="flex min-h-20 items-center gap-4 rounded-2xl border border-slate-200 p-4 hover:border-blue-300 hover:bg-blue-50"
              >
                <div className="flex size-11 items-center justify-center rounded-xl bg-blue-100 text-blue-700">
                  <Icon size={22} />
                </div>
                <div>
                  <p className="font-bold text-slate-900">{details.title}</p>
                  <p className="mt-1 text-xs text-slate-500">{details.description}</p>
                </div>
              </Link>
            )
          })}
        </div>
      </div>
    )
  }

  const details = roleDetails[selectedRole]

  const onSubmit = async (values: FormValues) => {
    setError('')
    if (!supabase) return setError('Supabase is not configured.')

    setRememberSession(values.remember)
    if (!values.remember) {
      // Clear any previously persisted session so this login stays tab-scoped.
      await supabase.auth.signOut({ scope: 'local' })
    }
    const { data, error: authError } = await supabase.auth.signInWithPassword({
      email: values.email,
      password: values.password,
    })
    if (authError) {
      await supabase.auth.signOut()
      return setError(authError.message)
    }

    try {
      const verification = await api.post(
        '/api/v1/roles/verify',
        { selected_role: selectedRole },
        { headers: { Authorization: `Bearer ${data.session.access_token}` } },
      )
      navigate(verification.data.dashboard)
    } catch (requestError) {
      await supabase.auth.signOut()
      setError(getErrorMessage(requestError, 'The selected role could not be verified.'))
    }
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-5">
      <div>
        <p className="text-sm font-semibold text-blue-700">{details.title}</p>
        <h1 className="mt-1 text-2xl font-bold text-slate-950">Welcome back</h1>
        <p className="mt-1 text-sm text-slate-500">{details.description}</p>
      </div>
      {error && <ErrorState message={error} />}
      <div>
        <label className="mb-2 block text-sm font-semibold text-slate-700" htmlFor="email">Email</label>
        <input id="email" type="email" autoComplete="email" className="min-h-12 w-full rounded-xl border border-slate-300 px-4 outline-none focus:border-blue-600" {...register('email')} />
        <p className="mt-1 text-xs text-red-600">{errors.email?.message}</p>
      </div>
      <div>
        <div className="mb-2 flex justify-between">
          <label className="text-sm font-semibold text-slate-700" htmlFor="password">Password</label>
          <Link to="/forgot-password" className="text-sm font-medium text-blue-700">Forgot password?</Link>
        </div>
        <div className="relative">
          <input
            id="password"
            type={showPassword ? 'text' : 'password'}
            autoComplete="current-password"
            className="min-h-12 w-full rounded-xl border border-slate-300 px-4 pr-12 outline-none focus:border-blue-600"
            {...register('password')}
          />
          <button type="button" className="absolute right-1 top-1 flex size-10 items-center justify-center text-slate-500" aria-label={showPassword ? 'Hide password' : 'Show password'} onClick={() => setShowPassword((value) => !value)}>
            {showPassword ? <EyeOff size={19} /> : <Eye size={19} />}
          </button>
        </div>
        <p className="mt-1 text-xs text-red-600">{errors.password?.message}</p>
      </div>
      <label className="flex min-h-11 items-center gap-3 text-sm text-slate-600">
        <input type="checkbox" className="size-5" {...register('remember')} onChange={(event) => setValue('remember', event.target.checked)} />
        Remember this session
      </label>
      <button type="submit" disabled={isSubmitting} className="min-h-12 w-full rounded-xl bg-blue-600 px-4 font-semibold text-white disabled:opacity-60">
        {isSubmitting ? 'Signing in...' : `Sign in as ${selectedRole}`}
      </button>
      {selectedRole === 'citizen' ? (
        <p className="text-center text-sm text-slate-600">New to RoadSage? <Link to="/register" className="font-semibold text-blue-700">Create account</Link></p>
      ) : (
        <p className="text-center text-xs text-slate-500">Authority and Admin accounts are provisioned securely.</p>
      )}
    </form>
  )
}

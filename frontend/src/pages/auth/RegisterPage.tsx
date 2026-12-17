import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { zodResolver } from '@hookform/resolvers/zod'
import { Link, useNavigate } from 'react-router-dom'
import { supabase } from '../../services/supabase'
import { ErrorState } from '../../components/ErrorState'

const schema = z.object({
  fullName: z.string().trim().min(2, 'Enter your full name'),
  email: z.email('Enter a valid email'),
  phoneNumber: z.string().trim().min(7, 'Enter a valid mobile number'),
  password: z.string().min(8, 'Use at least 8 characters'),
  confirmPassword: z.string(),
  terms: z.boolean().refine((value) => value, 'Accept the terms to continue'),
}).refine((values) => values.password === values.confirmPassword, {
  path: ['confirmPassword'],
  message: 'Passwords do not match',
})
type FormValues = z.infer<typeof schema>

export function RegisterPage() {
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const navigate = useNavigate()
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<FormValues>({
    resolver: zodResolver(schema),
  })

  const onSubmit = async (values: FormValues) => {
    setError('')
    setMessage('')
    if (!supabase) return setError('Supabase is not configured.')
    const { data, error: authError } = await supabase.auth.signUp({
      email: values.email,
      password: values.password,
      options: {
        data: { full_name: values.fullName, phone_number: values.phoneNumber },
      },
    })
    if (authError) return setError(authError.message)
    if (data.session) {
      navigate('/citizen/dashboard')
      return
    }
    setMessage('Registration succeeded, but Supabase requires session confirmation. Disable email confirmation in Supabase Auth settings.')
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
      <div><h1 className="text-2xl font-bold text-slate-950">Create citizen account</h1><p className="mt-1 text-sm text-slate-500">Authority accounts require administrative approval.</p></div>
      {error && <ErrorState message={error} />}
      {message && <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-700" role="status">{message}</div>}
      <div><label className="mb-2 block text-sm font-semibold" htmlFor="fullName">Full name</label><input id="fullName" autoComplete="name" className="min-h-12 w-full rounded-xl border border-slate-300 px-4" {...register('fullName')} /><p className="mt-1 text-xs text-red-600">{errors.fullName?.message}</p></div>
      <div><label className="mb-2 block text-sm font-semibold" htmlFor="regEmail">Email</label><input id="regEmail" type="email" autoComplete="email" className="min-h-12 w-full rounded-xl border border-slate-300 px-4" {...register('email')} /><p className="mt-1 text-xs text-red-600">{errors.email?.message}</p></div>
      <div><label className="mb-2 block text-sm font-semibold" htmlFor="phone">Mobile number</label><input id="phone" type="tel" autoComplete="tel" className="min-h-12 w-full rounded-xl border border-slate-300 px-4" {...register('phoneNumber')} /><p className="mt-1 text-xs text-red-600">{errors.phoneNumber?.message}</p></div>
      <div><label className="mb-2 block text-sm font-semibold" htmlFor="regPassword">Password</label><input id="regPassword" type="password" autoComplete="new-password" className="min-h-12 w-full rounded-xl border border-slate-300 px-4" {...register('password')} /><p className="mt-1 text-xs text-red-600">{errors.password?.message}</p></div>
      <div><label className="mb-2 block text-sm font-semibold" htmlFor="confirmPassword">Confirm password</label><input id="confirmPassword" type="password" autoComplete="new-password" className="min-h-12 w-full rounded-xl border border-slate-300 px-4" {...register('confirmPassword')} /><p className="mt-1 text-xs text-red-600">{errors.confirmPassword?.message}</p></div>
      <label className="flex min-h-11 items-start gap-3 text-sm text-slate-600"><input type="checkbox" className="mt-1 size-5" {...register('terms')} /><span>I accept the terms and conditions.</span></label><p className="text-xs text-red-600">{errors.terms?.message}</p>
      <button type="submit" disabled={isSubmitting} className="min-h-12 w-full rounded-xl bg-blue-600 px-4 font-semibold text-white disabled:opacity-60">{isSubmitting ? 'Creating account...' : 'Create account'}</button>
      <p className="text-center text-sm text-slate-600">Already have an account? <Link to="/login" className="font-semibold text-blue-700">Sign in</Link></p>
    </form>
  )
}

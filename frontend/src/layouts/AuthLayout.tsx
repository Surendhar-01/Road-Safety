import { Link, Outlet } from 'react-router-dom'

export function AuthLayout() {
  return (
    <main className="min-h-svh bg-slate-50 px-4 py-8 sm:px-6 lg:flex lg:items-center lg:justify-center lg:py-12">
      <div className="mx-auto w-full max-w-md">
        <Link to="/" className="mb-6 block text-center text-2xl font-bold text-blue-700">RoadSage</Link>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xl sm:p-8">
          <Outlet />
        </div>
      </div>
    </main>
  )
}

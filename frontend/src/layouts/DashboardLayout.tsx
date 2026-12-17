import { useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { LogOut, Menu, X } from 'lucide-react'
import { useAuth } from '../hooks/useAuth'

export function DashboardLayout({
  basePath,
  items,
  title,
}: {
  basePath: 'citizen' | 'authority' | 'admin'
  items: Array<{ label: string; href: string; icon: typeof Menu }>
  title: string
}) {
  const [open, setOpen] = useState(false)
  const location = useLocation()
  const { profile, signOut } = useAuth()

  return (
    <div className="min-h-svh bg-slate-50 lg:grid lg:grid-cols-[250px_minmax(0,1fr)]">
      <aside className={`${open ? 'translate-x-0' : '-translate-x-full'} fixed inset-y-0 left-0 z-50 w-[250px] border-r border-slate-200 bg-white p-4 transition-transform lg:sticky lg:top-0 lg:h-svh lg:translate-x-0`}>
        <div className="flex h-14 items-center justify-between px-2">
          <Link to={`/${basePath}/dashboard`} className="text-xl font-bold text-blue-700" onClick={() => setOpen(false)}>RoadSage</Link>
          <button type="button" className="min-h-11 min-w-11 lg:hidden" aria-label="Close menu" onClick={() => setOpen(false)}><X /></button>
        </div>
        <nav className="mt-3 space-y-1" aria-label={`${title} navigation`}>
          {items.map(({ label, href, icon: Icon }) => {
            const active = location.pathname === href
            return (
              <Link key={href} to={href} onClick={() => setOpen(false)} className={`flex min-h-11 items-center gap-3 rounded-xl px-3 text-sm font-medium ${active ? 'bg-blue-50 text-blue-700' : 'text-slate-600 hover:bg-slate-50'}`}>
                <Icon size={18} /><span>{label}</span>
              </Link>
            )
          })}
          <button type="button" onClick={() => void signOut()} className="flex min-h-11 w-full items-center gap-3 rounded-xl px-3 text-left text-sm font-medium text-red-600 hover:bg-red-50">
            <LogOut size={18} /><span>Logout</span>
          </button>
        </nav>
      </aside>
      {open && <button type="button" className="fixed inset-0 z-40 bg-slate-950/30 lg:hidden" aria-label="Close navigation" onClick={() => setOpen(false)} />}
      <div className="min-w-0">
        <header className="sticky top-0 z-30 flex min-h-16 items-center justify-between border-b border-slate-200 bg-white px-4 sm:px-6 lg:px-8">
          <button type="button" className="flex min-h-11 min-w-11 items-center justify-center lg:hidden" aria-label="Open menu" onClick={() => setOpen(true)}><Menu /></button>
          <p className="text-sm font-semibold text-slate-800">{title}</p>
          <p className="max-w-40 truncate text-sm text-slate-500">{profile?.full_name || profile?.email}</p>
        </header>
        <main className="w-full p-4 sm:p-6 lg:p-8"><Outlet /></main>
      </div>
    </div>
  )
}

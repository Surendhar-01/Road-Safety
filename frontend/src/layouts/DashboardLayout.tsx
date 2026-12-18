import { useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { ChevronDown, LogOut, Menu, ShieldCheck, UserRound, X } from 'lucide-react'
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
  const displayName = profile?.full_name || profile?.email || 'RoadSage User'
  const initials = displayName
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join('')
  const roleLabel =
    basePath === 'admin' ? 'Administrator' : basePath === 'authority' ? 'Authority officer' : 'Citizen'

  return (
    <div className="min-h-svh bg-slate-50 lg:grid lg:grid-cols-[250px_minmax(0,1fr)]">
      <aside className={`${open ? 'translate-x-0' : '-translate-x-full'} fixed inset-y-0 left-0 z-50 w-[250px] border-r border-slate-200 bg-white p-4 shadow-xl transition-transform lg:sticky lg:top-0 lg:h-svh lg:translate-x-0 lg:shadow-none`}>
        <div className="flex h-16 items-center justify-between px-2">
          <Link to={`/${basePath}/dashboard`} className="flex items-center gap-2.5" onClick={() => setOpen(false)}>
            <span className="grid size-9 place-items-center rounded-xl bg-blue-600 text-sm font-bold text-white shadow-sm">RS</span>
            <span className="text-xl font-bold text-slate-950">RoadSage</span>
          </Link>
          <button type="button" className="min-h-11 min-w-11 lg:hidden" aria-label="Close menu" onClick={() => setOpen(false)}><X /></button>
        </div>
        <div className="mx-1 mt-2 mb-4 flex items-center gap-3 rounded-2xl border border-slate-200 bg-slate-50 p-3">
          <span className="grid size-10 shrink-0 place-items-center rounded-full bg-blue-600 text-sm font-bold text-white">{initials || 'RS'}</span>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-slate-900">{displayName}</p>
            <p className="mt-0.5 flex items-center gap-1 text-xs text-slate-500"><ShieldCheck size={12} /> {roleLabel}</p>
          </div>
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
        <header className="sticky top-0 z-30 flex min-h-16 items-center justify-between border-b border-slate-200 bg-white/95 px-4 backdrop-blur sm:px-6 lg:px-8">
          <div className="flex items-center gap-2">
            <button type="button" className="flex min-h-11 min-w-11 items-center justify-center rounded-xl text-slate-700 hover:bg-slate-100 lg:hidden" aria-label="Open menu" onClick={() => setOpen(true)}><Menu /></button>
            <div>
              <p className="text-sm font-bold text-slate-900">{title}</p>
              <p className="hidden text-xs text-slate-500 sm:block">Road safety management workspace</p>
            </div>
          </div>
          <Link to={`/${basePath}/profile`} className="flex min-h-11 items-center gap-2 rounded-xl border border-slate-200 bg-white px-2 pr-3 shadow-sm transition hover:border-slate-300 hover:bg-slate-50" aria-label="Open profile">
            <span className="grid size-8 place-items-center rounded-lg bg-blue-50 text-xs font-bold text-blue-700"><UserRound size={16} /></span>
            <span className="hidden max-w-36 truncate text-sm font-semibold text-slate-700 sm:block">{displayName}</span>
            <ChevronDown size={14} className="hidden text-slate-400 sm:block" />
          </Link>
        </header>
        <main className="w-full p-4 sm:p-6 lg:p-8"><Outlet /></main>
      </div>
    </div>
  )
}

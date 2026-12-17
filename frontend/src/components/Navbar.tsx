import { useState } from 'react'
import { Menu, X } from 'lucide-react'
import { Link } from 'react-router-dom'

export function Navbar() {
  const [open, setOpen] = useState(false)
  const links = [
    ['Home', '#home'],
    ['About', '#about'],
    ['How It Works', '#how-it-works'],
    ['Features', '#features'],
  ]

  return (
    <header className="sticky top-0 z-50 border-b border-slate-200 bg-white/95 backdrop-blur">
      <nav className="mx-auto flex min-h-16 max-w-7xl items-center justify-between px-5 sm:px-8" aria-label="Main navigation">
        <Link to="/" className="text-xl font-bold text-blue-700" onClick={() => setOpen(false)}>
          RoadSage
        </Link>
        <button
          type="button"
          className="flex min-h-11 min-w-11 items-center justify-center rounded-lg text-slate-700 lg:hidden"
          aria-expanded={open}
          aria-label={open ? 'Close menu' : 'Open menu'}
          onClick={() => setOpen((value) => !value)}
        >
          {open ? <X /> : <Menu />}
        </button>
        <div className={`${open ? 'flex' : 'hidden'} absolute left-0 top-16 w-full flex-col border-b border-slate-200 bg-white p-5 shadow-lg lg:static lg:flex lg:w-auto lg:flex-row lg:items-center lg:border-0 lg:p-0 lg:shadow-none`}>
          {links.map(([label, href]) => (
            <a key={label} href={href} className="flex min-h-11 items-center px-3 text-sm font-medium text-slate-700 hover:text-blue-700" onClick={() => setOpen(false)}>
              {label}
            </a>
          ))}
          <div className="mt-3 flex flex-col gap-2 lg:mt-0 lg:ml-3 lg:flex-row">
            <Link to="/login" className="rounded-lg border border-blue-600 px-4 py-2.5 text-center text-sm font-semibold text-blue-700" onClick={() => setOpen(false)}>Login</Link>
            <Link to="/register" className="rounded-lg bg-blue-600 px-4 py-2.5 text-center text-sm font-semibold text-white" onClick={() => setOpen(false)}>Register</Link>
          </div>
        </div>
      </nav>
    </header>
  )
}

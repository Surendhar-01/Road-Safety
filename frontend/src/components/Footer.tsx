import { Link } from 'react-router-dom'

export function Footer() {
  return (
    <footer className="border-t border-slate-200 bg-slate-950 px-5 py-10 text-slate-300 sm:px-8">
      <div className="mx-auto flex max-w-7xl flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-lg font-bold text-white">RoadSage</p>
          <p className="mt-1 text-sm">Safer roads through connected observations.</p>
        </div>
        <div className="flex gap-5 text-sm">
          <Link to="/login">Login</Link>
          <Link to="/register">Register</Link>
        </div>
      </div>
    </footer>
  )
}

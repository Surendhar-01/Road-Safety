export function Loading({ label = 'Loading...' }: { label?: string }) {
  return (
    <div className="flex min-h-48 items-center justify-center" role="status">
      <div className="h-8 w-8 animate-spin rounded-full border-4 border-blue-100 border-t-blue-600" />
      <span className="ml-3 text-sm text-slate-600">{label}</span>
    </div>
  )
}

import { Construction } from 'lucide-react'
import { EmptyState } from '../components/EmptyState'

export function DashboardPlaceholder({ title }: { title: string }) {
  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-bold text-slate-950">{title}</h1>
      <EmptyState icon={Construction} title="This feature is coming in a later phase" description="Phase 2 includes navigation and foundations only. No workflow or fake records are active." />
    </div>
  )
}

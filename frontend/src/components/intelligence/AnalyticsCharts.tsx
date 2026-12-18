import type { ReactNode } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { BreakdownItem, MonthlyPoint } from '../../types/intelligence'

export const RISK_LEVEL_COLOR_MAP: Record<string, string> = {
  low: '#16a34a',
  medium: '#eab308',
  high: '#ea580c',
  critical: '#dc2626',
  pending_review: '#f59e0b',
  approved: '#10b981',
  rejected: '#dc2626',
  in_progress: '#3b82f6',
  completed: '#0d9488',
  pending: '#f59e0b',
  processing: '#3b82f6',
  failed: '#dc2626',
  resolved: '#10b981',
  submitted: '#64748b',
  under_review: '#f59e0b',
}

export const CHART_PALETTE = [
  '#2563eb',
  '#7c3aed',
  '#0891b2',
  '#16a34a',
  '#eab308',
  '#ea580c',
  '#dc2626',
  '#db2777',
  '#475569',
  '#0d9488',
]

function ChartEmpty({ message = 'No data for the current filters.' }: { message?: string }) {
  return (
    <div className="flex h-48 items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 text-center text-sm text-slate-500">
      {message}
    </div>
  )
}

export function BreakdownBarChart({
  data,
  colorFor,
  defaultColor = '#2563eb',
  height,
  horizontal = false,
  emptyMessage,
}: {
  data: BreakdownItem[]
  colorFor?: (name: string, index: number) => string
  defaultColor?: string
  height?: number
  horizontal?: boolean
  emptyMessage?: string
}) {
  if (!data || data.length === 0) return <ChartEmpty message={emptyMessage} />
  const resolvedHeight = height ?? Math.max(220, data.length * 38 + 48)
  if (horizontal) {
    const labels: Record<string, string> = {}
    for (const item of data) labels[item.name] = item.label ?? item.name.replaceAll('_', ' ')
    return (
      <ResponsiveContainer width="100%" height={resolvedHeight}>
        <BarChart
          data={data}
          layout="vertical"
          margin={{ top: 8, right: 24, bottom: 8, left: 8 }}
        >
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" horizontal={false} />
          <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
          <YAxis
            type="category"
            dataKey="name"
            width={150}
            tick={{ fontSize: 11 }}
            tickFormatter={(value: string) => labels[value] ?? value}
          />
          <Tooltip
            formatter={(value) => [String(value), 'Count']}
            labelFormatter={(label) => labels[String(label)] ?? String(label)}
          />
          <Bar dataKey="value" radius={[0, 6, 6, 0]}>
            {data.map((item, index) => (
              <Cell
                key={`${item.name}-${index}`}
                fill={
                  colorFor
                    ? colorFor(item.name, index)
                    : RISK_LEVEL_COLOR_MAP[item.name] ??
                      CHART_PALETTE[index % CHART_PALETTE.length] ??
                      defaultColor
                }
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    )
  }
  return (
    <ResponsiveContainer width="100%" height={resolvedHeight}>
      <BarChart data={data} margin={{ top: 8, right: 16, bottom: 24, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
        <XAxis
          dataKey="name"
          tick={{ fontSize: 11 }}
          interval={0}
          angle={-20}
          textAnchor="end"
          height={56}
        />
        <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
        <Tooltip formatter={(value) => [String(value), 'Count']} />
        <Bar dataKey="value" radius={[6, 6, 0, 0]}>
          {data.map((item, index) => (
            <Cell
              key={`${item.name}-${index}`}
              fill={
                colorFor
                  ? colorFor(item.name, index)
                  : RISK_LEVEL_COLOR_MAP[item.name] ??
                    CHART_PALETTE[index % CHART_PALETTE.length] ??
                    defaultColor
              }
            />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

export function BreakdownPieChart({
  data,
  colorFor,
  emptyMessage,
}: {
  data: BreakdownItem[]
  colorFor?: (name: string, index: number) => string
  emptyMessage?: string
}) {
  if (!data || data.length === 0) return <ChartEmpty message={emptyMessage} />
  return (
    <ResponsiveContainer width="100%" height={260}>
      <PieChart>
        <Pie
          data={data}
          dataKey="value"
          nameKey="name"
          innerRadius={52}
          outerRadius={86}
          paddingAngle={2}
        >
          {data.map((item, index) => (
            <Cell
              key={`${item.name}-${index}`}
              fill={
                colorFor
                  ? colorFor(item.name, index)
                  : RISK_LEVEL_COLOR_MAP[item.name] ??
                    CHART_PALETTE[index % CHART_PALETTE.length]
              }
            />
          ))}
        </Pie>
        <Tooltip formatter={(value) => [String(value), 'Count']} />
        <Legend wrapperStyle={{ fontSize: 12 }} />
      </PieChart>
    </ResponsiveContainer>
  )
}

export function MonthlyTrendChart({
  data,
  color = '#2563eb',
  secondary,
  emptyMessage,
}: {
  data: MonthlyPoint[]
  color?: string
  secondary?: { dataKey: 'avg_score'; name: string; color: string }
  emptyMessage?: string
}) {
  if (!data || data.length === 0) return <ChartEmpty message={emptyMessage} />
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={data} margin={{ top: 8, right: 24, bottom: 8, left: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
        <XAxis dataKey="month" tick={{ fontSize: 11 }} />
        <YAxis yAxisId="left" allowDecimals={false} tick={{ fontSize: 11 }} />
        {secondary && (
          <YAxis
            yAxisId="right"
            orientation="right"
            domain={[0, 100]}
            tick={{ fontSize: 11 }}
          />
        )}
        <Tooltip />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Line
          yAxisId="left"
          type="monotone"
          dataKey="count"
          name="Count"
          stroke={color}
          strokeWidth={2.5}
          dot={{ r: 3 }}
        />
        {secondary && (
          <Line
            yAxisId="right"
            type="monotone"
            dataKey={secondary.dataKey}
            name={secondary.name}
            stroke={secondary.color}
            strokeWidth={2}
            strokeDasharray="5 3"
            dot={{ r: 2 }}
            connectNulls
          />
        )}
      </LineChart>
    </ResponsiveContainer>
  )
}

export function ChartCard({
  title,
  description,
  children,
}: {
  title: string
  description?: string
  children: ReactNode
}) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
      <h3 className="text-sm font-bold text-slate-900">{title}</h3>
      {description && <p className="mt-0.5 text-xs text-slate-500">{description}</p>}
      <div className="mt-3">{children}</div>
    </section>
  )
}

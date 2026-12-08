'use client'

import React from 'react'

interface SupportOpsChartProps {
  title?: string
  metric?: string
  value?: number
  trend?: 'up' | 'down' | 'flat'
  series?: Array<{ label: string; value: number }>
}

export default function SupportOpsChart({
  title = 'Support Ops',
  metric,
  value,
  trend = 'flat',
  series = [],
}: SupportOpsChartProps) {
  const trendIcon = trend === 'up' ? '↑' : trend === 'down' ? '↓' : '→'
  const max = Math.max(1, ...series.map((s) => s.value))

  return (
    <div className="bg-white rounded-xl border border-gray-200 shadow-sm p-4">
      <div className="flex items-center justify-between mb-3">
        <span className="text-sm font-semibold text-gray-800">{title}</span>
        {metric && (
          <span className="text-xs text-gray-500">
            {metric}: <span className="font-semibold text-gray-900">{value ?? 0}</span>{' '}
            <span className={trend === 'up' ? 'text-emerald-600' : trend === 'down' ? 'text-red-600' : 'text-gray-400'}>
              {trendIcon}
            </span>
          </span>
        )}
      </div>
      <div className="flex items-end gap-1 h-20">
        {series.map((s, i) => (
          <div key={i} className="flex-1 flex flex-col items-center gap-1">
            <div
              className="w-full bg-blue-500 rounded-t"
              style={{ height: `${Math.round((s.value / max) * 100)}%` }}
            />
            <span className="text-[10px] text-gray-400 truncate w-full text-center">
              {s.label}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}

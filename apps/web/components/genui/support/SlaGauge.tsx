'use client'

import React from 'react'

interface SlaGaugeProps {
  caseNumber?: string
  priority?: string
  responseHours?: number
  resolutionHours?: number
  elapsedHours?: number
  status?: 'on_track' | 'at_risk' | 'breached'
}

const STATUS_STYLES: Record<string, string> = {
  on_track: 'bg-emerald-500',
  at_risk: 'bg-amber-500',
  breached: 'bg-red-500',
}

export default function SlaGauge({
  caseNumber,
  priority,
  responseHours = 0,
  resolutionHours = 0,
  elapsedHours = 0,
  status = 'on_track',
}: SlaGaugeProps) {
  const pct = resolutionHours > 0
    ? Math.min(100, Math.round((elapsedHours / resolutionHours) * 100))
    : 0

  return (
    <div className="bg-white rounded-xl border border-gray-200 shadow-sm p-4">
      <div className="flex items-center justify-between mb-2">
        <span className="text-sm font-semibold text-gray-800">
          SLA — {caseNumber ?? '—'}
        </span>
        <span className="text-xs text-gray-500">{priority ?? ''}</span>
      </div>
      <div className="w-full h-2 bg-gray-100 rounded-full overflow-hidden">
        <div
          className={`h-full ${STATUS_STYLES[status] ?? 'bg-gray-400'}`}
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className="flex justify-between mt-1 text-xs text-gray-500">
        <span>{elapsedHours}h elapsed</span>
        <span>{resolutionHours}h target</span>
      </div>
    </div>
  )
}

'use client'

import React from 'react'

interface ActionEntry {
  id: string
  actor: string
  action: string
  timestamp: string
  detail?: string
}

interface CaseActionLogProps {
  caseNumber?: string
  entries?: ActionEntry[]
}

export default function CaseActionLog({
  caseNumber,
  entries = [],
}: CaseActionLogProps) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 shadow-sm p-4">
      <div className="text-sm font-semibold text-gray-800 mb-3">
        Action Log — {caseNumber ?? '—'}
      </div>
      {entries.length === 0 ? (
        <p className="text-sm text-gray-400">No actions recorded.</p>
      ) : (
        <ol className="space-y-2">
          {entries.map((e) => (
            <li key={e.id} className="text-sm border-l-2 border-blue-200 pl-3">
              <div className="flex items-center justify-between">
                <span className="font-medium text-gray-800">{e.action}</span>
                <span className="text-xs text-gray-400">{e.timestamp}</span>
              </div>
              <div className="text-xs text-gray-500">
                {e.actor}
                {e.detail ? ` — ${e.detail}` : ''}
              </div>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

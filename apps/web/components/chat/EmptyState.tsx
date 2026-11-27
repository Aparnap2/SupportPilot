'use client'

import React from 'react'

interface EmptyStateProps {
  onSend?: () => void
}

export function EmptyState({ onSend }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center h-full text-gray-400">
      <p className="text-sm">No messages yet.</p>
      {onSend && (
        <button onClick={onSend} className="mt-2 text-xs text-blue-600">
          Start
        </button>
      )}
    </div>
  )
}

export default EmptyState

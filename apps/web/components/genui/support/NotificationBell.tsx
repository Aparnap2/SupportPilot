'use client'

import React, { useState } from 'react'
import { Bell } from 'lucide-react'

interface Notification {
  id: string
  message: string
  read?: boolean
}

interface NotificationBellProps {
  notifications?: Notification[]
  onMarkRead?: (ids: string[]) => void
}

export default function NotificationBell({
  notifications = [],
  onMarkRead,
}: NotificationBellProps) {
  const [open, setOpen] = useState(false)
  const unread = notifications.filter((n) => !n.read).length

  return (
    <div className="relative inline-block">
      <button
        onClick={() => setOpen((v) => !v)}
        className="relative p-2 rounded-lg hover:bg-gray-100"
        aria-label="Notifications"
      >
        <Bell className="w-5 h-5 text-gray-600" />
        {unread > 0 && (
          <span className="absolute -top-0.5 -right-0.5 bg-red-500 text-white text-[10px] font-bold rounded-full w-4 h-4 flex items-center justify-center">
            {unread}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 mt-2 w-72 bg-white border border-gray-200 rounded-xl shadow-lg z-50">
          <div className="px-3 py-2 border-b text-sm font-semibold text-gray-700">
            Notifications
          </div>
          <ul className="max-h-64 overflow-y-auto">
            {notifications.length === 0 && (
              <li className="px-3 py-4 text-sm text-gray-400 text-center">
                No notifications
              </li>
            )}
            {notifications.map((n) => (
              <li
                key={n.id}
                className={`px-3 py-2 text-sm border-b last:border-b-0 ${
                  n.read ? 'text-gray-400' : 'text-gray-800 font-medium'
                }`}
              >
                {n.message}
              </li>
            ))}
          </ul>
          {unread > 0 && onMarkRead && (
            <button
              onClick={() => onMarkRead(notifications.filter((n) => !n.read).map((n) => n.id))}
              className="w-full px-3 py-2 text-xs text-blue-600 hover:bg-gray-50"
            >
              Mark all read
            </button>
          )}
        </div>
      )}
    </div>
  )
}

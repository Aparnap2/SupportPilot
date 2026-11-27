'use client'

import React from 'react'
import { Shell } from '@/components/shell/Shell'
import { Rail } from '@/components/shell/Rail'
import SupportOpsChart from '@/components/genui/support/SupportOpsChart'
import NotificationBell from '@/components/genui/support/NotificationBell'

export const dynamic = 'force-dynamic'

export default function SupportOpsPage() {
  return (
    <Shell rail={<Rail />}>
      <div className="p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold text-gray-900">Support Ops Dashboard</h1>
            <p className="text-sm text-gray-500">Volume, SLA compliance, and notifications.</p>
          </div>
          <NotificationBell notifications={[]} />
        </div>
        <SupportOpsChart
          title="Cases by status"
          metric="Open"
          value={12}
          trend="up"
          series={[
            { label: 'Open', value: 12 },
            { label: 'Pending', value: 5 },
            { label: 'Resolved', value: 30 },
          ]}
        />
      </div>
    </Shell>
  )
}

'use client'

import React from 'react'
import { Shell } from '@/components/shell/Shell'
import { Rail } from '@/components/shell/Rail'
import SlaGauge from '@/components/genui/support/SlaGauge'
import CaseActionLog from '@/components/genui/support/CaseActionLog'

export const dynamic = 'force-dynamic'

export default function TeamLeadPage() {
  return (
    <Shell rail={<Rail />}>
      <div className="p-6 space-y-4">
        <h1 className="text-2xl font-bold text-gray-900">Team Lead Dashboard</h1>
        <p className="text-sm text-gray-500">Escalations, SLA tracking, and case actions.</p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <SlaGauge caseNumber="00012345" priority="High" responseHours={4} resolutionHours={24} elapsedHours={6} status="at_risk" />
          <CaseActionLog
            caseNumber="00012345"
            entries={[
              { id: '1', actor: 'agent', action: 'Escalated', timestamp: '2026-11-27T10:00:00Z', detail: 'SLA at risk' },
            ]}
          />
        </div>
      </div>
    </Shell>
  )
}

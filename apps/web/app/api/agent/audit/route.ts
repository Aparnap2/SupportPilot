import { NextRequest } from 'next/server'
import { signAgentToken } from '@/lib/auth/agent-token'

export const runtime = 'nodejs'

/**
 * Audit proxy — GET /api/agent/audit?thread_id=…
 * Forwards to agent-core GET /agent/audit with a freshly minted agent token.
 * Agent-core enforces tenant/run ownership before returning events.
 */
export async function GET(req: NextRequest) {
  const userId = req.headers.get('x-user-id')
  const role = req.headers.get('x-role')
  const organizationId = req.headers.get('x-org-id')

  if (!userId || !role) {
    return Response.json({ error: 'Unauthorized — missing session' }, { status: 401 })
  }

  const threadId = req.nextUrl.searchParams.get('thread_id')
  if (!threadId) {
    return Response.json({ error: 'thread_id is required' }, { status: 400 })
  }

  const agentToken = await signAgentToken({
    userId,
    role,
    organizationId: organizationId ?? undefined,
    orgRole: req.headers.get('x-org-role') ?? undefined,
  })

  const agentUrl = `${process.env.AGENT_CORE_URL ?? 'http://localhost:8000'}/agent/audit?thread_id=${encodeURIComponent(threadId)}`

  let agentResp: Response
  try {
    agentResp = await fetch(agentUrl, {
      method: 'GET',
      headers: { Authorization: `Bearer ${agentToken}` },
    })
  } catch (err) {
    return Response.json({ error: 'Agent core unavailable', detail: String(err) }, { status: 502 })
  }

  const text = await agentResp.text()
  return new Response(text, {
    status: agentResp.status,
    headers: { 'Content-Type': 'application/json' },
  })
}

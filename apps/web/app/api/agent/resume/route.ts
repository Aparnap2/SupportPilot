import { NextRequest } from 'next/server'
import { signAgentToken } from '@/lib/auth/agent-token'

export const runtime = 'nodejs'

/**
 * Resume proxy — forwards a human approval decision to agent-core POST /resume.
 *
 * Identity comes ONLY from middleware-injected headers (verified session).
 * The minted agent token carries the caller's support role; agent-core
 * re-verifies approver authority, tenant, run ownership, and active
 * membership before resuming, and rejects non-pending runs (409) so an
 * action can never be dispatched twice.
 */
export async function POST(req: NextRequest) {
  const userId = req.headers.get('x-user-id')
  const role = req.headers.get('x-role')
  const organizationId = req.headers.get('x-org-id')

  if (!userId || !role) {
    return Response.json({ error: 'Unauthorized — missing session' }, { status: 401 })
  }

  let body: Record<string, unknown>
  try {
    body = await req.json()
  } catch {
    return Response.json({ error: 'Invalid JSON body' }, { status: 400 })
  }

  const threadId = body.thread_id as string | undefined
  const decision = body.decision as string | undefined
  if (!threadId || !decision) {
    return Response.json({ error: 'thread_id and decision are required' }, { status: 400 })
  }

  const agentToken = await signAgentToken({
    userId,
    role,
    organizationId: organizationId ?? undefined,
    orgRole: req.headers.get('x-org-role') ?? undefined,
  })

  const agentUrl = `${process.env.AGENT_CORE_URL ?? 'http://localhost:8000'}/resume`

  let agentResp: Response
  try {
    agentResp = await fetch(agentUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${agentToken}`,
      },
      body: JSON.stringify({
        thread_id: threadId,
        decision,
        comments: (body.comments as string | undefined) ?? '',
      }),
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

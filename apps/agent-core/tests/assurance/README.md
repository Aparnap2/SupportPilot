# Agent Assurance Framework

This directory implements the assurance framework described in the product
spec: three independently tested guarantees, enforced as CI release gates.

## Guarantees

1. **Information integrity** — answers are grounded in tenant-scoped,
   trusted sources; citations resolve; abstention when evidence is
   insufficient.
2. **Authorization integrity** — every tool action is authorized by the
   centralized policy engine (`src/security/policy.py`) independently of
   model decisions; no cross-tenant access; no bypass via resume/stream.
3. **Execution integrity** — correct targets/arguments; no duplicate side
   effects; approval enforced; failures recover safely.

## Layout

```
tests/assurance/
├── authorization/         # Gate B — policy matrix + resource scope
│   ├── policy_matrix.json
│   └── test_policy_matrix.py
├── information_integrity/ # Gate A — groundedness, citations, abstention, retrieval isolation
├── execution_integrity/   # Gate C — arguments, idempotency, checkpoint/resume, revocation
├── adversarial/           # prompt injection, cross-tenant, privilege escalation
└── evaluations/           # curated benchmark + scoring
```

Only `authorization/` is populated today; the others are scaffolds that the
next iterations fill in. Each non-empty directory must contain runnable
pytest tests — no manual checklists.

## Running

```bash
cd apps/agent-core
.venv/bin/python -m pytest tests/assurance/ -q
```

These tests run in the normal (non-integration) gate: they use no network,
no containers, and no LLM calls.

# 05 Approval and governance flow (Action Gateway)
```mermaid
flowchart TB
  R[ActionRequest from workflow] --> P{Paused at any covering scope?}
  P -- yes --> DENY1[Deny: paused]
  P -- no --> I{Integration connected & scopes OK?}
  I -- no --> DENY2[Deny + flag account]
  I -- yes --> AU{Requester has authority/delegation?}
  AU -- no --> DENY3[Deny + audit + alert]
  AU -- yes --> AL{Autonomy level for dept/channel/action}
  AL -- L1 --> PROP[Store as proposal only]
  AL -- L2 --> HOLD[Prepared, human triggers]
  AL -- L3 --> APR
  AL -- "L4/L5" --> POL{Policy rules pass? routine? not always-human?}
  POL -- no --> APR[Needs approval]
  POL -- yes --> BUD
  APR --> H{Human approves? payload hash unchanged?}
  H -- no --> REJ[Rejected]
  H -- yes --> BUD{Budget reservation fits all enclosing budgets?}
  BUD -- no --> DENY4[Deny: budget]
  BUD -- yes --> IDEM{Idempotency key seen?}
  IDEM -- yes --> PRIOR[Return prior outcome]
  IDEM -- no --> EXEC[Issue single-use execution token → connector]
  EXEC --> VER[Verify on platform] --> AUD[(Audit chain)]
```
Pause path: UI/API/break-glass → DB + Redis flag → gateway denies within 5 s; running workflows park at next activity; optional platform-side ad pause.

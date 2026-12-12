# 04 End-to-end marketing workflow
```mermaid
flowchart LR
  A[Understand business] --> B[Research] --> C[Objectives + weights] --> D[Strategy] --> E[Plan campaigns & calendar]
  E --> F[Brief] --> G[Master content] --> H{QA stage 1-3}
  H -- fail --> G
  H -- pass --> I[Channel adaptation] --> J{Pre-publish QA}
  J -- fail --> I
  J -- pass --> K{{Action Gateway}}
  K -- needs approval --> L[Approval queue] --> K
  K -- allow --> M[Publish] --> N[Verify + store external id]
  N --> O[Measure via sync runs] --> P[Hero content?]
  P -- yes --> Q[Paid flow]
  O --> R[Optimize: experiments + decision engine] --> S[Learning records] --> D
```

## Business state machine
```mermaid
stateDiagram-v2
  [*] --> Draft
  Draft --> Planned
  Planned --> Assigned
  Assigned --> InProgress
  InProgress --> QAReview
  QAReview --> RevisionRequired
  RevisionRequired --> InProgress
  QAReview --> Approved
  Approved --> AwaitingApproval
  AwaitingApproval --> Approved
  Approved --> Scheduled
  Scheduled --> Executing
  Executing --> Completed
  Completed --> Measuring
  Measuring --> Optimizing
  Optimizing --> Archived
  Executing --> Failed
  QAReview --> Rejected
  InProgress --> Blocked
  Blocked --> InProgress
  Scheduled --> Paused
  Executing --> Paused
  Paused --> Scheduled
  Planned --> Cancelled
  Scheduled --> Cancelled
```
Paused, Blocked and Cancelled are reachable from every active state; only representative edges are drawn. A resume returns to the state held before the pause.

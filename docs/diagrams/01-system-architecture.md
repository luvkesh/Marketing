# 01 System architecture

## Layers (from the reference image)
```mermaid
flowchart TB
  BI["Company Objectives & Brand Intelligence<br/>goals · budgets · knowledge · policies"]
  CMO["AI Chief Marketing Officer<br/>strategy · orchestration · decisions"]
  subgraph WF["AI Workforce (12 departments)"]
    D1[Executive Strategy]; D2[Market Intelligence]; D3[Content Planning]; D4[Creative Production]
    D5[Quality Assurance]; D6[Organic Marketing]; D7[Website & SEO]; D8[Paid Advertising]
    D9[Community]; D10[Analytics]; D11[Experimentation]; D12[Governance]
  end
  GW{{"Action Gateway<br/>pause · authority · autonomy · policy · budget · idempotency"}}
  EX["Execution layer<br/>social · websites · ads · email · CRM"]
  ME["Independent Measurement Engine<br/>verified data · KPI calc · attribution · evidence"]
  OPT["Continuous Learning & Optimization"]
  BI <--> CMO --> WF --> GW --> EX --> ME --> OPT --> CMO
  D12 -. enforces .- GW
```

## Runtime components
```mermaid
flowchart LR
  U[Browser: Next.js] -->|HTTPS + SSE| API[FastAPI API]
  WH[Webhook ingress] --> INBOX[(inbox)]
  API --> PG[(Postgres + RLS + pgvector)]
  API --> R[(Redis)]
  API --> S3[(Object storage)]
  API --> T[Temporal]
  T --> OW[orchestration-worker]
  T --> AW[agent-worker]
  T --> MW[media-worker]
  T --> CW[connector-worker]
  T --> XW[measurement-worker]
  AW --> MG[Model gateway] --> P1[(LLM / image / video providers)]
  CW --> V[(Vault / KMS)]
  CW --> EXT[(Platform APIs)]
  XW --> EXT
  OW --> PG
  AW --> PG
  XW --> PG
```

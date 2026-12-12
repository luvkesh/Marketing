# Risk Register

Status: Phase 0 draft v0.1. Likelihood/Impact: L/M/H.

| ID | Risk | L | I | Mitigation | Owner |
|---|---|---|---|---|---|
| R01 | Platform app reviews delayed/denied (Meta, TikTok audit, LinkedIn CMA, YouTube audit) | H | H | File in P1; assisted mode fallback; wave plan; partner with approved aggregator as contingency | Product |
| R02 | Platform policy/API/pricing changes (e.g. X pricing) | H | M | Capability profiles versioned; connector isolation; cost tracked per call | Eng |
| R03 | Scope size far exceeds team capacity | H | H | Strict phase gates; measure velocity in P1; cut breadth (channels) not depth (governance) | Product |
| R04 | Cross-tenant data leak | L | H | RLS + tests + pen test | Eng |
| R05 | Prompt injection causes harmful action | M | H | No side-effect tools for agents; deterministic gateway | Eng |
| R06 | Overspend due to race/delayed reporting | M | H | Atomic reservations, platform-side caps, reconciliation buffer, pause | Eng |
| R07 | AI publishes inaccurate/brand-damaging content | M | H | QA gates, approved claims only, L1 default, escalation lists | Product |
| R08 | Fabricated or misleading metrics | M | H | Measurement independence, classification, provenance, numeric guard | Eng |
| R09 | Attribution misleads optimization | H | M | Sufficiency gates; incrementality preferred; labels | Data |
| R10 | AI costs exceed revenue per tenant | M | H | Per-org AI budgets, routing, caching, metered pricing | Product |
| R11 | Provider lock-in / outage | M | M | Model gateway with fallback; eval-based switching | Eng |
| R12 | Legal/regulatory (privacy, AI labelling, ad disclosures) across markets | M | H | Counsel review per launch market; policy engine rules | Legal |
| R13 | Copyright/licensing of generated or sourced assets | M | M | Licence records, provider indemnity terms, QA reviewer | Legal |
| R14 | Temporal operational complexity | M | M | Temporal Cloud; team training; workflow versioning discipline | Eng |
| R15 | Insufficient data for small tenants → optimization never triggers | H | L | Transparent "insufficient evidence"; pooled priors only from tenant's own data; advisory mode | Data |
| R16 | Over-building UI before backend works | M | M | Nav shows only functional modules; PRD rule 10 | Eng |
| R17 | Unclear first customer → wrong priorities | M | H | Resolve OD-01 | Aertrip |
| R18 | Market availability (e.g. TikTok in India) | M | M | market_availability in capability profiles | Product |
| R19 | Key-person dependency on AI-assisted dev continuity | M | M | CLAUDE.md, ADRs, PROJECT_STATUS discipline | Eng |

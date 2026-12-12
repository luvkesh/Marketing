# 03 Agent hierarchy
```mermaid
flowchart TB
  CMO((AI CMO))
  CMO --> D1[D1 Executive Strategy<br/>Strategy Dir · Campaign Strategy · MarOps · Resource Alloc]
  CMO --> D2[D2 Research<br/>Market · Competitor · Trend · Audience · Keyword · Listening]
  CMO --> D3[D3 Content Strategy<br/>Editorial Dir · Calendar · Campaign Planner · Opportunity]
  CMO --> D4[D4 Creative<br/>Creative Dir · Copy · Social · Design · Video · Script · Motion · Audio · Localization]
  CMO --> D5[D5 QA & Brand<br/>Brand Guardian · Fact Check · Visual · Editorial · Compliance · Licensing · Platform Policy]
  CMO --> D6[D6 Organic Social<br/>Channel Specialist × each platform profile]
  CMO --> D7[D7 Website/SEO/Email]
  CMO --> D8[D8 Paid Media<br/>Director · Strategy · Buyer · Creative · Budget Opt · Audience · Analyst · Experiments]
  CMO --> D9[D9 Community & Reputation]
  CMO --> D10[D10 Analytics<br/>read-only on Measurement]
  CMO --> D11[D11 Experimentation]
  D12[["D12 Governance (deterministic services)<br/>Financial Controller · Permissions · Compliance rules · Risk · Data Integrity · Ops Audit"]]
  D12 -. constrains .-> CMO
  D12 -. constrains .-> D6 & D7 & D8 & D9
  D4 -->|artifacts| D5
  D5 -->|approved| D6 & D7 & D8
  D10 -->|verified insights| CMO
  D11 -->|validated learnings| CMO
```
Rule: creator (D4/D7/D8 creative) and final reviewer (D5) are always different definitions.

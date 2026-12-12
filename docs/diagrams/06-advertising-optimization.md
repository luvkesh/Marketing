# 06 Advertising optimization flow
```mermaid
flowchart TB
  O[Organic post metrics] --> N[Normalize vs channel/format/audience baseline]
  N --> HS[Hero score: performance + commercial intent + brand fit + quality]
  HS --> OPP{Opportunity above threshold?}
  OPP -- no --> X[Keep monitoring]
  OPP -- yes --> OBJ[Define objective + hypothesis + KPI]
  OBJ --> CAMP[Draft campaign + test budget]
  CAMP --> QA[Creative & policy QA] --> GW{{Action Gateway: budget reservation + autonomy}}
  GW --> L[Launch] --> LP[Learning period: no changes]
  LP --> M[Measure: spend reconciled, conversions deduped]
  M --> SUF{Sample & attribution confidence sufficient?}
  SUF -- no --> WAIT[Wait / extend test; mark insufficient evidence]
  SUF -- yes --> EV[Evaluate vs weighted objectives & floors]
  EV --> D{Decision}
  D -- scale --> GW
  D -- revise creative/audience --> CAMP
  D -- pause --> GW
  D --> REC[(Decision record: rationale, data refs, expected outcome)]
  REC --> LATER[Observed outcome back-filled → learning record]
```

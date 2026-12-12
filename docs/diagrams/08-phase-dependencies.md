# 08 Phase dependency graph
```mermaid
flowchart LR
  P0[P0 Architecture] --> P1[P1 Foundation & BI] --> P2[P2 Orchestration & Measurement]
  P2 --> P3[P3 Research & Planning] --> P4[P4 Creative & QA]
  P2 --> P4
  P4 --> P5[P5 Organic]
  P4 --> P6[P6 Website/SEO]
  P5 --> P7[P7 Paid & Commercial]
  P6 --> P7
  P7 --> P8[P8 Autonomous Optimization] --> P9[P9 Enterprise]
  AR[[Platform app reviews<br/>start in P1]] -.-> P5 & P7
```

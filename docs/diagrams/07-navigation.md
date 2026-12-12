# 07 Application navigation hierarchy
```mermaid
flowchart LR
  ROOT[App shell: brand switcher · ⌘K · pause pill · approvals · activity feed]
  ROOT --> H[Command Centre]
  ROOT --> CB[Company & Brand] --> CB1[Profile] & CB2[Products] & CB3[Audiences] & CB4[Competitors] & CB5[Guidelines & Claims] & CB6[Knowledge]
  ROOT --> WF[AI Workforce] --> WF1[Hierarchy] & WF2[Agents] & WF3[Autonomy]
  ROOT --> RH[Research Hub] --> RH1[Findings] & RH2[Opportunities]
  ROOT --> ST[Strategy & Objectives] --> ST1[Strategy] & ST2[Objectives & Weights]
  ROOT --> CM[Campaigns]
  ROOT --> CAL[Content Calendar]
  ROOT --> CS[Creative Studio]
  ROOT --> AL[Asset Library]
  ROOT --> PC[Publishing Centre]
  ROOT --> AD[Advertising Centre]
  ROOT --> WS[Website & SEO]
  ROOT --> CC[Community]
  ROOT --> AN[Analytics & Reports] --> AN1[Provenance explorer]
  ROOT --> EXP[Experiments & Learning]
  ROOT --> WB[Workflows]
  ROOT --> GOV[Approvals & Governance] --> G1[Approvals] & G2[Policies] & G3[Budgets] & G4[Audit] & G5[Emergency controls]
  ROOT --> SET[Integrations & Admin]
```

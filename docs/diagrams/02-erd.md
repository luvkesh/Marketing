# 02 Entity relationship diagrams (core, by domain)
Full column lists: docs/DATABASE_SCHEMA.md. Every tenant entity carries organization_id (omitted below).

## Governance & tenancy
```mermaid
erDiagram
  ORGANIZATION ||--o{ BRAND : owns
  ORGANIZATION ||--o{ MEMBERSHIP : has
  USER ||--o{ MEMBERSHIP : holds
  ROLE ||--o{ MEMBERSHIP : grants
  ROLE }o--o{ PERMISSION : includes
  ORGANIZATION ||--o{ POLICY : defines
  ORGANIZATION ||--o{ AUTONOMY_SETTING : configures
  ORGANIZATION ||--o{ PAUSE_SWITCH : controls
  ACTION_REQUEST ||--o| APPROVAL : may_need
  ACTION_REQUEST ||--o| BUDGET_RESERVATION : may_hold
  ORGANIZATION ||--o{ AUDIT_EVENT : records
```

## Business intelligence & planning
```mermaid
erDiagram
  BRAND ||--o{ PRODUCT : sells
  BRAND ||--o{ MARKET : targets
  BRAND ||--o{ AUDIENCE_SEGMENT : defines
  BRAND ||--o{ COMPETITOR : tracks
  BRAND ||--o{ BRAND_GUIDELINE : versioned
  BRAND ||--o{ APPROVED_CLAIM : has
  BRAND ||--o{ KNOWLEDGE_DOCUMENT : stores
  KNOWLEDGE_DOCUMENT ||--o{ KNOWLEDGE_CHUNK : split_into
  BRAND ||--o{ VERIFIED_BUSINESS_FACT : confirms
  RESEARCH_FINDING }o--o{ RESEARCH_SOURCE : cites
  BRAND ||--o{ BUSINESS_OBJECTIVE : pursues
  BUSINESS_OBJECTIVE ||--o{ KPI_TARGET : measured_by
  KPI_DEFINITION ||--o{ KPI_TARGET : versioned_in
  BRAND ||--o{ MARKETING_STRATEGY : versions
  MARKETING_STRATEGY ||--o{ CAMPAIGN : drives
  CAMPAIGN ||--o{ CAMPAIGN : parent_of
  CAMPAIGN ||--o{ CALENDAR_ENTRY : schedules
  CONTENT_PILLAR ||--o{ CALENDAR_ENTRY : classifies
  CONTENT_OPPORTUNITY ||--o| CALENDAR_ENTRY : becomes
  BUSINESS_OBJECTIVE ||--o{ CALENDAR_ENTRY : justifies
```

## Creative, distribution, orchestration
```mermaid
erDiagram
  CAMPAIGN ||--o{ MASTER_CONTENT : contains
  MASTER_CONTENT ||--o{ CHANNEL_ADAPTATION : derives
  CREATIVE_ASSET ||--o{ ASSET_VERSION : versions
  CREATIVE_ASSET ||--o| ASSET_LICENSE : licensed_by
  CHANNEL_ADAPTATION }o--o{ ASSET_VERSION : uses
  CHANNEL_ADAPTATION ||--o{ QA_REVIEW : reviewed_by
  BRAND ||--o{ CHANNEL_ACCOUNT : connects
  CHANNEL_CAPABILITY_PROFILE ||--o{ CHANNEL_ACCOUNT : describes
  CHANNEL_ADAPTATION ||--o{ PUBLICATION : published_as
  CHANNEL_ACCOUNT ||--o{ PUBLICATION : hosts
  PUBLICATION ||--o{ PUBLISHING_ATTEMPT : tries
  WORKFLOW_DEFINITION ||--o{ WORKFLOW_INSTANCE : instantiates
  WORKFLOW_INSTANCE ||--o{ TASK : contains
  TASK ||--o{ TASK_DEPENDENCY : depends
  TASK ||--o{ AGENT_EXECUTION : runs
  AGENT_DEFINITION ||--o{ AGENT_EXECUTION : versioned_by
  AGENT_EXECUTION ||--o{ MODEL_USAGE : costs
```

## Commercial, measurement & learning
```mermaid
erDiagram
  BRAND ||--o{ AD_ACCOUNT : connects
  AD_ACCOUNT ||--o{ AD_CAMPAIGN : runs
  AD_CAMPAIGN ||--o{ AD_GROUP : has
  AD_GROUP ||--o{ ADVERTISEMENT : has
  BUDGET ||--o{ BUDGET_RESERVATION : holds
  BUDGET ||--o{ SPEND_RECORD : tracks
  CONVERSION ||--o{ ATTRIBUTION_RECORD : credited
  ORDER ||--o{ ATTRIBUTION_RECORD : credited
  DATA_SOURCE ||--o{ SYNC_RUN : syncs
  SYNC_RUN ||--o{ METRIC_OBSERVATION : produces
  METRIC_CALCULATION }o--o{ METRIC_OBSERVATION : computed_from
  KPI_DEFINITION ||--o{ METRIC_CALCULATION : formula_for
  EXPERIMENT ||--o{ EXPERIMENT_RESULT : yields
  EXPERIMENT_RESULT ||--o{ LEARNING_RECORD : supports
  OPTIMIZATION_DECISION }o--o{ METRIC_CALCULATION : based_on
  OPTIMIZATION_DECISION ||--o| ACTION_REQUEST : executes_via
```

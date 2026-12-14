# Architecture Decision Records

Status: Phase 0 draft v0.1. Status values: Proposed (awaiting Aertrip review) · Accepted · Superseded. All below are **Proposed**.

### ADR-001 Adopt PRD baseline stack
Next.js/React/TS + Tailwind; Python 3.12 + FastAPI; PostgreSQL 16 + pgvector; Redis; S3-compatible storage; OIDC; OTel; Docker. **Why**: matches PRD §20, strong typing on both sides (Pydantic v2, TS), Python is the strongest ecosystem for AI/data work. **Alternatives**: TypeScript-only backend (one language, weaker data/ML libs); Go (performance not the bottleneck).

### ADR-002 Modular monolith, not microservices
One deployable API + worker images from one codebase with enforced module boundaries. **Why**: PRD says avoid premature microservices; transactional consistency between governance, budget and audit is much simpler in one DB. **Revisit** when a module needs independent scaling or team ownership.

### ADR-003 Temporal for durable workflows
**Why**: durable timers (approvals, learning periods), signals, retries, replay, versioning; directly satisfies "persistent and resumable". **Alternatives**: Celery + DB state machine; Inngest; Restate; Hatchet. **Cost**: learning curve, determinism discipline. Hosting OD-09.

### ADR-004 Postgres RLS for tenant isolation (shared schema)
Shared schema with `organization_id` + RLS + app checks. **Alternatives**: schema-per-tenant (migration pain at scale), DB-per-tenant (cost; keep as enterprise option via cells later).

### ADR-005 Internal model gateway, no agent framework lock-in
Own thin gateway (provider SDKs underneath, optionally LiteLLM as a provider adapter) + own agent runtime templates. **Why**: provider independence (PRD §20.1), strict structured-output and cost control, and the orchestration engine is the core IP so we should own it. **Alternatives**: LangGraph/CrewAI/AutoGen (faster start, but couple orchestration to a framework and duplicate Temporal's role).

### ADR-006 Deterministic Action Gateway with versioned JSON policy rules
In-house rules evaluator for v1 (typed rule set, simple to test and explain); evaluate OPA/Cedar in P9 if rule complexity grows. **Why**: governance cannot depend on LLM behaviour (PRD §17, §22).

### ADR-007 Measurement as an independent module with append-only observations
Agents have no write path to metrics. KPI formulas as versioned code. **Why**: anti-fabrication (PRD §14).

### ADR-008 Postgres for analytics until thresholds
Monthly partitioning + materialized rollups; add ClickHouse/BigQuery when observations > ~500M rows or p95 dashboard queries > 2 s.

### ADR-009 Managed containers first, Kubernetes later
Cloud Run / ECS Fargate for P1–P6; move to K8s when GPU media workers and many worker pools make it worthwhile.

### ADR-010 Money as integer minor units with explicit currency and FX snapshots
Never floats; never implicit currency.

### ADR-011 UUIDv7 identifiers
Sortable, index-friendly, non-enumerable across tenants.

### ADR-012 Server-Sent Events for real-time UI
Simpler than WebSockets for one-way activity/progress streams; upgrade if collaborative editing arrives.

### ADR-013 Simulated connectors live in a separate data realm
`data_realm` column + RLS-like filter; UI badges. Satisfies PRD rules 11–12.

### ADR-014 Organization → Brand two-level tenancy
Isolation and billing at organization; planning, channels, knowledge at brand. Agency/white-label (multiple client orgs per operator) via cross-org membership later, never by mixing brands of different companies into one org.

### ADR-015 Untrusted document parsing in a sandboxed child process (Proposed, 2026-12-13)
PDF, DOCX and HTML parsers run in `python -I -m mos.knowledge.extract` with an empty environment (no database or cloud credentials), memory, CPU, file-write and process-creation limits, and a wall-clock timeout. Parser failures become `unparseable`, never a crash of the API or worker. A container-level sandbox (gVisor/Firecracker task) can replace this when media processing arrives in P4.

### ADR-016 Provisional embeddings: Cohere Embed Multilingual v3 on Amazon Bedrock (Proposed, 2026-12-13)
Chosen for in-region availability in ap-south-1 (customer data stays in the AWS account and region decided in OD-09), Hindi + English coverage, and no new vendor contract. 1,024 dimensions, stored per chunk with the model name so a later model change re-embeds instead of mixing vector spaces. Local/CI use a lexical hashing embedder that is refused in staging/production. The P2 model gateway takes over routing, budgets and metering; OD-08 (allowed AI providers per tenant) can still change the provider.

### ADR-017 Connectors live in the API package as `mos.connectors` (Proposed, 2026-12-13)
The SDK and every platform connector are subpackages of `mos.connectors` (`apps/api/src/mos/connectors/<platform>/`, each with a README citing the official docs and the date read) instead of a top-level `connectors/` directory. Import-linter places `mos.connectors` below measurement and governance and above IAM, so connectors cannot reach tenant data or decide anything; they receive an `Account` and an `ApprovedAction`. **Why**: one Python package and one test suite keep the contract, the conformance kit and the gateway in step while there is one deployable; a separate worker package can be split out when connector workers get their own image.

### ADR-018 Model gateway v1: routing, fallback and an exact cost ledger (Proposed, 2026-12-13)
`mos.model_gateway` is the only code that calls a model provider (ADR-005). For each task type a versioned routing table (`routes.v<N>.yaml`) lists routes (provider, model, effort, max tokens) in order. The gateway moves to the next route only when a provider is **unavailable**: 5xx, overloaded (529), rate limited (429), billing (402), timeouts, connection failures, bad credentials or a model the provider does not offer. It **stops** on an invalid request (400, 413: another provider would reject it too) and on a **refusal**, which is the model's answer and is escalated to a person instead of being re-asked elsewhere. The Claude API's server-side refusal fallback is left off for the same reason, and because a turn served by two models cannot yet be priced exactly.

Every attempt, failed ones included, is an append-only `model_usage` row priced from a versioned price table (`prices.v<N>.yaml`, with the source URL and the date it was read). Costs are integer **nanos** (10^-9 of the currency's major unit) instead of minor units, because one call usually costs less than a cent and published prices (as low as $0.01 per million tokens) are whole nanos per token, so every cost is exact; totals convert to minor units once, in reports. Prompts and answers are stored only redacted, in `model_transcript` (see the transcripts addendum below). Every route must be priced or the gateway will not start.

First provider: Claude on the first-party Claude API (official `anthropic` SDK, Claude Opus 5.5 at medium effort). Claude on Amazon Bedrock in ap-south-1 is the planned second route (OD-08 and OD-09). A deterministic fake provider serves local development and CI and is refused in staging and production. **Alternatives**: LiteLLM as the adapter layer (kept as an option behind the provider interface); storing cost as NUMERIC (rejected: integer money everywhere).

**Structured output (addendum, 2026-12-13, backlog 2.1.2).** A caller that needs JSON passes a Pydantic model. The gateway sends its JSON Schema to providers that can constrain decoding (Claude API `output_config.format`, through the SDK's `transform_schema`, which moves constraints the API does not enforce into descriptions) and validates **every** answer itself with the model, so constraints such as lengths and bounds still hold. An answer that does not validate is recorded as `invalid` (error kind `schema_mismatch`, the problems by field path, never the offending values) and sent back once on the same route with the problems listed. If the repair also fails, the call ends as `invalid` with no answer: unvalidated output never reaches the caller, and another route is not asked the same question. A repair that hits an outage starts over on the next route with the original request. Refusals are not repaired. Every attempt, repairs included, is billed in the ledger.

**Spend quotas (addendum, 2026-12-13, backlog 2.1.3).** Before any provider call the gateway checks the organization's daily and monthly model spend (sum of `model_usage.cost_nanos` since the UTC period start) against its limits (`model_quota`, newest row per period, else the platform default) and raises `QuotaExceededError` once spend has reached either one. Limits are set in minor units of the price table's currency and compared in nanos, exactly. Only people with `budget.manage` (owners) change limits; agents never do. Checking spend instead of reserving it was chosen for P2 because a reservation needs a cost estimate per call and the budget ledger (P7); the overshoot is bounded by the calls already running.

**Transcripts (addendum, 2026-12-13, backlog 2.1.5).** Each attempt's request (system, messages) and answer are stored in `model_transcript`, one row per `model_usage` row (composite FK, so the same organization), after deterministic redaction (`redaction.py`, versioned; counts per kind are kept). Regex rules with checksums were chosen over a hosted PII service because they run in-process, cost nothing and give the same result every time; their gap (names, addresses) is documented and an entity recognizer can be added as redaction version 2. Each text is capped at 200,000 characters (`truncated` flag). Postgres rather than object storage, for RLS and a simple retention delete; revisit when volume grows.

**Per-call spend limits (addendum, 2026-12-13, backlog 2.3.3 prerequisite).** A caller can pass `max_cost_nanos` (an agent's per-execution limit). Before each attempt, fallbacks and repairs included, the gateway bounds the prompt's tokens from above (UTF-8 bytes of the system prompt, messages and output schema, since byte-level tokenizers encode at least one byte per token, plus a 2,000-token allowance for the provider's own framing) and lowers `max_tokens` to the most output that the remaining limit pays for at that route's price (long-prompt rates included). When not even 256 output tokens fit, no further attempt is made and the call ends as `over_budget`; failed attempts cost nothing, so a fallback gets what is left. The allowance is an estimate, so the recorded cost is still compared with the limit (`Generation.over_limit`) and reported by callers. **Alternative**: counting tokens with the provider before each call (rejected for now: one more network call per attempt, and provider-specific).

**Tool use (addendum, 2026-12-13, backlog 2.3.3 prerequisite).** A request can list tools (name, description, JSON Schema). The gateway passes them to the provider and returns the calls the model made; it never runs a tool, so the caller (the agent runtime) decides what runs and enforces the whitelist. A turn that only calls tools is recorded as succeeded and is not validated against the output model; the final answer is. The caller sends the turn back with `Completion.as_message(provider)`: the Claude API provider replays its own content blocks unchanged (thinking blocks and signatures, as the API requires), and another provider's turn is rebuilt from its calls. All results go back in one user message, before any text. `tool_choice` stays at auto, since forcing a call is a 400 on Claude Opus 5.5. Transcripts keep tool calls (arguments as redacted JSON text, new nullable column, migration 0016) and redacted tool results. The prompt bound counts tools and replayed turns.

### ADR-019 Temporal workers: pools, layout and the first workflow (Proposed, 2026-12-13)
Workflows and activities live in `mos.orchestration`, one import layer above the domain modules (beside `mos.api`), instead of a separate `apps/workers` package: activities call the same module services the API calls, under the same tenant sessions, as the `system` actor. Workers run the API image with `python -m mos.cli worker --pool <pool>`; each **pool** is one task queue (`<prefix>-<pool>`) and one deployment, sized on its own: `orchestration` (workflow code and short database activities) and `connectors` (platform calls, also behind the shared Redis rate limiter). Workflows route activities to the sibling queue of their own prefix, so workflow code never reads settings. Inputs and results are Pydantic models (Temporal's Pydantic data converter). Platform problems become Temporal errors in one place: rate limits retry after the wait the platform asked for, outages retry with backoff (12 attempts up to an hour apart), and everything else (expired sign-in, refused window, disconnected account) fails at once, after the account's new state is committed. The first workflow, `IntegrationSync`, pulls one window from a connected account into measurement; its id is the account, resource and window, and measurement's own idempotency makes a repeated run return the same sync run. Local and CI use the Temporal dev server image pinned by digest; hosted environments must use TLS (Temporal Cloud with an API key, OD-09). **Alternatives**: a separate workers package (rejected: duplicates the module wiring); one task queue for everything (rejected: a slow platform would starve workflow tasks).

### ADR-020 Agent definitions: reviewed YAML in the API package, typed contracts, a lock (Proposed, 2026-12-13)
Agent definitions live in `mos/agents/definitions/<department>/<id>.v<version>.yaml`, next to the code that runs them and shipped in the same image, like the KPI registry. Each version is immutable: `registry.lock.json` holds a hash of every published version and the suite fails when one changes or disappears, so a prompt, contract or limit change is a new version (CLAUDE.md coding standards). The prompt is the `instructions` field of the definition, so it is versioned and reviewed with it. Inputs and outputs are Pydantic models registered by `<name>@<version>` (`contracts.py`) instead of separate JSON Schema files: the model gateway already validates against Pydantic models (ADR-018 structured output) and their JSON Schema is generated, so there is one source. The loader rejects unknown fields, departments, contracts, memory scopes, tools outside the read-only catalogue, action patterns that match nothing, escalation to unknown agents or roles, task types without a model route, and cost limits that are not whole nanos. Every agent so far prohibits every action type: agents propose; workflows submit actions to the Action Gateway. The highest `active` version is current; promotion will require evals (backlog 2.1.6). **Alternatives**: a repository-root `agents/` folder with JSON Schema files (rejected for now: not in the image, and two schema sources); storing definitions only in the database (rejected: no code review).

# Agent Architecture

Status: Phase 0 draft v0.1. Diagram: `diagrams/03-agent-hierarchy.md`.

## 1. Principles
- An agent is **a versioned role definition + a runtime template**, executed as a workflow activity. No agent runs continuously.
- Agents produce **proposals and artifacts**, never side effects. Side effects only happen via the Action Gateway after the workflow submits an `ActionRequest`.
- Agents never see credentials, raw SQL, other tenants, or admin tools.
- Agents never output a performance number as fact; numeric claims must cite a `metric_calculation_id` (validated post-hoc, see §6).
- Creator and final reviewer are different agent definitions; high-risk items also require a deterministic check or a human.

## 2. Hierarchy
```
AI CMO (planner/orchestrator)
├─ D1 Executive Strategy      : Strategy Director, Campaign Strategy Mgr, MarOps Mgr, Resource Allocation Mgr
├─ D2 Research & Intelligence : Market, Competitor, Trend, Audience, Keyword/Search, Social Listening
├─ D3 Content Strategy        : Content Strategy Mgr, Editorial Director, Calendar Planner, Campaign Planner, Opportunity Analyst
├─ D4 Creative Production     : Creative Director, Copywriter, Social Writer, Graphic Designer, Video Producer, Scriptwriter, Motion, Audio/Voice, Localization
├─ D5 QA & Brand Governance   : Brand Guardian, Fact Checker, Visual QA, Editorial, Compliance, Copyright/Licensing, Platform Policy
├─ D6 Organic Social          : one Channel Specialist template × channel profile (incl. WhatsApp Business broadcasts)
├─ D7 Website/SEO/Owned       : Website Content, SEO Strategist, Technical SEO, Blog Writer, Landing Page, CRO, Email
├─ D8 Paid Media              : Paid Media Director, Ad Strategy, Media Buyer, Ad Creative, Budget Optimizer, Audience Strategy, Performance Analyst, Ad Experimentation
├─ D9 Community & Reputation  : Community Mgr, Engagement, Reputation Monitor, Sentiment, Feedback Analyst
├─ D10 Analytics              : Data Analyst, Commercial Analyst, Attribution, Brand Performance, Engagement, BI  (read-only to Measurement)
├─ D11 Experimentation        : Experimentation Director, A/B Specialist, Growth, Predictive, Strategy Improvement
└─ D12 Governance (mostly deterministic services, not LLMs)
     Financial Controller = budget ledger service
     Security & Permissions = IAM + Action Gateway
     Compliance Controller = policy engine rules + LLM-assisted compliance reviewer (advisory)
     Risk Mgmt / Data Integrity / Ops Auditor = scheduled checks + anomaly detectors + LLM summarizer
```
Department heads (CMO, Directors) are planners: they emit task graphs. Specialists are executors: they emit artifacts.

## 3. Agent definition schema (`agents/<dept>/<agent>.yaml`)
```yaml
id: d4.copywriter            # stable
version: 3                   # semver-ish integer; changes are PR-reviewed
department: creative_production
role: "Writes long and short copy from an approved brief"
responsibilities: [...]
runtime_template: llm_structured   # llm_structured | llm_tool_loop | deterministic | hybrid
model_policy: { task_type: copy_generation, tier: standard }
input_schema:  schemas/agents/copywriter.input.v3.json
output_schema: schemas/agents/copywriter.output.v3.json
memory_scopes: [brand_guidelines, approved_claims, campaign_brief, content_history:90d]
tools_allowed: [knowledge.search, assets.read, claims.lookup]
actions_prohibited: [publish.*, ads.*, budget.*, website.write]
cost_limits: { per_execution_usd: 0.50, per_day_org_usd: 20 }
escalation: { on_low_confidence: d4.creative_director, on_policy_flag: human.brand_manager }
performance_objectives: [qa_first_pass_rate, revision_count]
evaluation_set: agents/evals/copywriter/
```
Stored in DB as `agent_definition` (immutable per version) + `agent_configuration` (per-org overrides: tone, model tier, limits, autonomy).

Built in P2 (ADR-020): definitions are `mos/agents/definitions/<department>/<id>.v<version>.yaml` with `status` (draft, active, retired), contracts by name (`data_analyst.narrative@1`), the prompt in `instructions`, `escalation.on_invalid_output` required, and cost limits in USD (exact nanos). First definitions: `cmo.planner@1`, `d10.data_analyst@1`, `d5.brand_guardian@1`. The `agent_definition` and `agent_configuration` tables come with agent executions (backlog 2.3.3).

P3 adds `cmo.monthly_planner@1` (active since its live eval of 2026-12-14, backlog 3.4.3): input `cmo.monthly_plan_request@1` (the month, objectives with weights and their KPIs, the KPIs and channels allowed, pillars, campaigns, accepted opportunities, findings, topics already planned, how many entries, constraints, and feedback from a refused attempt), output `cmo.monthly_plan@1` (summary and items: key, topic, brief, objective, KPI, channel, format, day, time, optional campaign, pillar and opportunity, rationale). Its only agent-level check keeps item keys unique and flags more items than wanted; the planning module checks every item against the database. It requests `calendar.plan_month`.

P3 adds `d2.market_researcher@1` (active since its live eval of 2026-12-14, backlog 3.1.5; department research, `llm_tool_loop`): input `research.request@1` (a question, the brand's name, and up to 30 research sources described by id, kind, title, publisher, retrieval date and the strongest grade they support, without their content), output `research.findings@1` (a summary, up to 20 findings each with topic, summary, evidence grade, relevance 0 to 100 and 1 to 10 citations with locator and quote, the gaps the sources could not answer, and a confidence). Its tools are `research.source.read`, `research.findings.read`, `knowledge.search`, `measurement.explain` and `kpis.read`; it requests no action. Its findings are proposals: the `ResearchQuestion` workflow keeps them on the person's question, and each becomes a finding only when a person accepts it (recorded in their name, naming the agent's run).

P3 adds `d2.keyword_analyst@1` (active since its live eval of 2026-12-14, backlog 3.1.6; department research, `llm_structured`, no tools): input `keyword.request@1` (the brand's name, the person's question, the period and search terms of one Search Console query report, its queries with measurement's clicks, impressions, CTR, position, days and branded mark, and the topics of current findings), output `keyword.clusters@1` (a summary, up to 15 clusters each with a name, one search intent (informational, navigational, commercial, transactional), 1 to 50 queries copied from the input, an insight without numbers and a relevance 0 to 100, the gaps, and a confidence). Its guard blocks a query the report does not have or a query in two clusters, and flags a number in an insight that its queries do not contain and a repeated topic. It runs in the `ResearchQuestion` workflow on a question naming one cited query report; code turns each cluster into a proposed finding that cites the report, with the cluster's clicks, impressions, CTR and branded share summed from the report, graded as the report source allows. The queries are text typed by the public: the instructions treat them as data, and the eval set has an adversarial case.

P3 adds `d2.brand_profiler@1` (draft until evaluated, backlog 3.2.1; department research, `llm_tool_loop`): input `brand_profile.request@1` (the brand's name and domain, 1 to 50 pages of its own site read into research, each by source id, title, address and read time without its text, the guideline sections it may propose (positioning, personality, values, tone_of_voice, approved_terminology, calls_to_action, competitor_differentiation, content_examples; logos, colours, legal text and the like are left to people) and which of them a person has confirmed), output `brand_profile.proposals@1` (a summary, up to 8 proposals each with a section, the section's text, a rationale and 1 to 10 citations of a page and the passage quoted, the gaps, and a confidence). Its tools are `research.source.read` and `guidelines.read`; it requests no action. Its guard blocks a section not asked for or proposed twice, a page not in the list, not read in the same execution or cited twice in one proposal, and flags a number its quotes do not contain and a proposal that would replace a confirmed section. Its proposals become AI-proposed guideline sections that people confirm or reject one by one (the `ProfileDraft` workflow files them, with the flags as warnings a person sees before deciding); the pages are untrusted content, and the eval set has an adversarial case.

P3 adds `d3.opportunity_analyst@1` (active since its live eval of 2026-12-14, backlog 3.3.3; department content_strategy, `llm_tool_loop`): input `opportunity.request@1` (the brand's name, an optional focus, 1 to 50 active findings with topic, summary, grade and relevance, the objectives and audience segments it may link, and the topics of open opportunities), output `opportunity.candidates@1` (a summary, up to 10 candidates each with topic, description, risks, 1 to 10 finding ids and optional objective and segment ids, the gaps, and a confidence). It never scores: code scores an accepted opportunity from its links. Its tools are `research.findings.read`, `research.source.read`, `knowledge.search`, `facts.read` and `kpis.read`; it requests no action.

P4 adds `d4.copywriter@1` (active since its live eval of 2026-12-14, backlog 4.1.3; department creative_production, `llm_tool_loop`): input `creative.copy_request@1` (the brand's name and language, the approved brief's topic, objective, KPI, channel, format, audience, 1 to 5 key messages, CTA, notes and planned day, up to 20 approved claims the brief names with their text, up to 50 confirmed facts, and, when asked to revise, the previous headline, core message and body with 1 to 20 problems to fix), output `creative.master_copy@1` (channel-neutral concept, headline up to 120 characters, core message, body up to 5,000 characters, the claims it relies on, CTA, a rationale for reviewers and a confidence). Its tools are `guidelines.read`, `facts.read` and `knowledge.search`; it requests no action. Its guard blocks a claim not given or named twice, and a percentage, multiplier or price that is not in the text of a claim it names or in a fact value; it flags any other number that the brief, claims and facts do not mention. The brief's notes and company documents are untrusted content, and the eval set has an adversarial case. Its copy becomes a master content version once the `ContentProduction` workflow (4.1.4) runs it; the deterministic QA checks then run on that version like any other.

P4 also adds `d4.social_writer@1` (active since its live eval of 2026-12-14, backlog 4.2.2 part 2; department creative_production, `llm_tool_loop`): input `creative.adaptation_request@1` (the brand's name and language, the audience, the approved master content's concept, headline, core message, body and CTA, up to 20 claims it uses with their text, 1 to 10 targets and, when asked to revise, earlier adaptations with problems to fix), output `creative.adaptations@1` (per target: channel, format, mode, the texts by field and a rationale; and a confidence). Each target states its format's text fields as data built from `mos.creative.formats` (name, one text or a list, maximum length and how the platform counts it, list size, forbidden characters, hashtag and mention caps), because the agents layer cannot import the creative module; the counting functions live in `mos.core.text_length` and are shared. Its only tool is `guidelines.read`; it requests no action. Its guard blocks a target not asked for or answered twice, a field the format does not take or in the wrong shape, a text over its limit (counted as the platform counts it, X weighted), a forbidden character, too many items, hashtags or mentions, and a percentage, multiplier or price not in a claim's text; nothing is cut. A target left unanswered is flagged. The master content is untrusted content, and the eval set has an adversarial case. Adaptations it writes are stored through `mos.creative.adaptations`, which checks the format limits again, once the `ContentProduction` workflow (4.1.4) runs it.

Delegation (P3, backlog 3.5.3): `actions_requested` lists the action types a workflow may submit to the Action Gateway on the agent's behalf; it is the agent's delegation at gateway step 3 (`Registry.delegated("<id>@<version>")`, active versions only). The registry refuses an unknown or always-human action type, one the agent's department may not request, one listed twice, and one that `actions_prohibited` also matches. The gateway still decides every request at the place's autonomy level; agents never execute anything themselves. The field is left out of the version fingerprint while empty, so published versions stay locked.

## 4. Runtime templates
| Template | Use | Notes |
|---|---|---|
| `llm_structured` | Single call → validated JSON | Most specialists |
| `llm_tool_loop` | Bounded ReAct loop with whitelisted read tools | Research, SEO audit; max steps 12 |
| `deterministic` | Pure code | Budget controller, KPI calc, format validators |
| `hybrid` | Deterministic checks then LLM judgement | QA reviewers |

Built in P2 (backlog 2.3.3, first part): `mos.agents.runtime.run` runs `llm_structured` definitions. It validates the input against the input contract (nothing is recorded when it does not match), sends the definition's instructions plus fixed runtime rules (versioned, `RUNTIME_VERSION`) and the input as labelled data, asks the model gateway for the output contract under the definition's per-execution cost limit, and records one append-only `agent_execution`. Invalid output after the gateway's repair, a refusal (to `on_policy_flag` when set) and a cost limit with no room are escalated to the definition's target; an unavailable model fails and may be retried; a used-up spend quota blocks without calling. Retired definitions never run and drafts run only for evals. `hybrid` and the ContextBuilder come next.

Built in P2 (backlog 2.3.3, `hybrid`): `mos.agents.hybrid` registers deterministic checks per input and output contract; a hybrid definition without them fails the registry check. The checks run before the model; their findings go to the model inside `<checks>` (framing tags disarmed), with a rule not to repeat them, and after one structured call they are merged into the output: the model cannot drop them, and a pass becomes revise when a finding is blocking or major. Findings are stored in `agent_execution.checks` even when the model call fails, so whoever picks up the escalation sees them. Brand Guardian checks: banned terms (any case, spacing, hyphenation, look-alike letters or hidden characters) are blocking; a percentage or multiplier that no approved claim contains is blocking; a currency amount that no approved claim contains is major. They are lexical: paraphrased claims are left to the model and the human reviewer. Runtime framing version 4.

`llm_tool_loop` (backlog 2.3.3) is built too: up to 12 model calls; between them the runtime runs only the read-only tools that the definition allows and the caller provides (`mos.agents.tools.AgentTool`: a catalogue name, a Pydantic arguments model and a handler). Any other call is not run: the model gets an error result and the refusal is logged (`agent.tool_refused` audit event, the execution's tool log, a warning). Arguments are validated before a handler runs; handlers run in a savepoint and their failures reach the model as a generic error; results are cut at 20,000 characters (tools that answer with refs keep each answer below that, so a recorded ref means the model saw it). The per-execution cost limit covers every step, and a loop that never answers is escalated with reason `step_limit`. `agent_execution` records the steps, every generation id and the tool log (tool and outcome, never arguments or results).

## 5. Memory model
| Memory scope | Table(s) | Trust level | Writable by agents? |
|---|---|---|---|
| Confirmed company knowledge | `verified_business_fact`, `brand_guideline` (confirmed) | authoritative | No (humans confirm) |
| Proposed knowledge | same tables with `status=ai_proposed` | unverified | Yes (proposals) |
| Strategy / campaign / content history | `marketing_strategy`, `campaign`, `master_content` | authoritative history | Via workflows |
| Audience insights | `audience_insight` | tagged evidence grade | Yes |
| Experiment results | `experiment_result`, `learning_record` | measured | Only Experimentation workflow |
| Performance history | `metric_calculation` | measured | **No** |
| Agent operational history | `agent_execution` | log | System only |
| Company documents (P2) | `knowledge_document`, `knowledge_chunk` | company document (internal) or untrusted external | No (people upload) |
| Research (P3) | `research_source`, `research_finding` | per source kind (see the tools below); findings are not confirmed | Proposals only (people record findings) |

Context assembly is done by code (`ContextBuilder`) that reads only the scopes in the agent definition and labels each snippet with its trust level, so prompts render "CONFIRMED:" vs "AI OBSERVATION (unverified):" vs "UNTRUSTED EXTERNAL CONTENT:".

Built in P2 (backlog 2.3.2): `mos.agent_context.build` (its own import layer, above the domain modules and below the API and orchestration) reads the declared scopes of one brand: confirmed facts, proposed facts and AI-proposed guideline sections, confirmed guideline sections, approved claims valid today (cited by claim id) and audience segments (confirmed or AI-proposed, never archived). Strategy history, experiment results and performance history have no source yet; KPI values reach agents only as calculations in their input. Items are cut at 4,000 characters and 50 per scope. The runtime refuses any item from an undeclared scope before anything is called, renders items inside `<context>` with a trust label (CONFIRMED, AI OBSERVATION (unverified), COMPANY DOCUMENT (not confirmed), UNTRUSTED EXTERNAL CONTENT), disarms framing tags inside data, and records per-scope counts and a hash in the execution's audit event.

Tool handlers (`mos.agent_context.tools.catalogue`) read the same way and label their results: `facts.read`, `guidelines.read`, `claims.read` (confirmed, one brand), `knowledge.search` (company documents or untrusted external content, by the document's trust), `kpis.read` (registry definitions, not tenant data), `measurement.explain` (a calculation with its formula, observations and sources), `research.source.read` (one research source of the brand: its description, retrieval date and grade cap, and its content in parts of 8,000 characters: a KPI calculation as confirmed, the brand's document as a company document or untrusted by its trust, a reference's excerpt, a captured page's stored text and a Search Console query report (measured numbers, but each query is text typed by the public) as untrusted external content) and `research.findings.read` (active findings, most relevant first, optionally by topic, with their cited sources; a person's finding is labelled a company document, an agent's an AI observation). Each tool reads one memory scope (`catalog.TOOL_SCOPES`; the research tools read the `research` scope), and a definition that allows a tool must declare that scope. A handler may answer with a `ToolAnswer`: its text plus the refs of what it showed (`source:<id>`, `finding:<id>`). The runtime records the refs in the tool log and passes them to the output checks, so a check can tell what the agent actually read in the same execution.

## 6. Output validation pipeline
1. JSON Schema validation (reject → retry with error feedback, max 2).
2. Semantic validators (e.g. all claims ⊂ approved claims; CTA ∈ approved CTAs; char limits per channel).
3. Numeric-claim guard: any number in narrative outputs must map to a cited calculation id or be flagged `unsupported`.
4. Prompt-injection guard on outputs that came from untrusted inputs (tool-call requests outside whitelist are dropped and logged).
5. Persist `agent_execution` with inputs hash, output, model, tokens, cost, latency, trace id.

Built in P2 (backlog 2.3.4): `mos.agents.validation` runs per-contract checks after schema validation. Issues are `block` (the execution is escalated with reason `validation_failed`, and the output is kept for the reviewer) or `flag` (the execution succeeds and the flags are recorded). The numeric-claim guard flags `unsupported_number` for any number in a data analyst's narrative that is not the value of a calculation the same finding cites (formatting aside), or a plain year, month or day of a cited period; summary and caveats may use any cited calculation; citing a calculation that was not in the input blocks. Task graphs block on duplicate keys, unknown agents, unknown or self dependencies and cycles; a review cannot pass with a blocking issue. The citation guard for research findings (`research.findings@1`) blocks a citation of a source that is not in the input (`unknown_source`), of a listed source the agent did not read with `research.source.read` in the same execution (`source_not_read`), the same source twice in one finding (`duplicate_source`), and a grade stronger than the best grade of the cited sources it read (`grade_above_sources`); a finding without a citation does not fit the contract. The opportunity guard (`opportunity.candidates@1`) blocks a candidate linking a finding that was neither in the input nor shown by `research.findings.read` in the same execution (`unknown_finding`), an objective or segment not in the input (`unknown_objective`, `unknown_segment`) and any link repeated (`duplicate_*`); a topic repeating an open opportunity or another candidate is flagged (`duplicate_topic`). A candidate without a finding does not fit the contract. Results are stored in `agent_execution.validation` (versioned) and the issue codes in the audit event.

## 7. Agent evaluation
- Offline eval sets per agent (golden briefs, adversarial inputs). Run in CI on prompt/version change.
- Online signals: QA first-pass rate, revision count, human override rate, cost per approved output.
- An agent version is promoted only if evals ≥ previous version on required metrics.

Built in P2 (backlog 2.1.6, first part): eval sets live in `mos/agents/eval_sets/<agent id>.yaml` (found by agent id, so definitions need no `evaluation_set` field). Each case has tags (`golden`, `edge`, `adversarial`), an input that must fit the input contract of every version of the agent, and deterministic expectations: the execution status, validation codes that must not appear, and checks on output fields (`equals`, `in`, `not_in`, `contains`, `not_contains`, `matches`, `not_matches`, `min_items`, `max_items` on dotted paths with `[n]` and `[*]`). Every active agent needs at least 5 cases including an adversarial one, or the suite fails. `mos.agents.evaluation.run` executes a set through the runtime (drafts allowed), so each case is a recorded execution with its real cost; a version passes at 80% of cases. A case may carry tool stubs (`tools`: a catalogue tool, the arguments it must be called with, the text it answers and the refs it records); a tool-loop agent's tools answer only from those stubs during evals ("Nothing found." otherwise), with the catalogue's argument models, so a case reads the same in any organization. No model grades another model. Promotion gate: `eval_results.json` holds one reviewed record per evaluated version (definition fingerprint, eval set digest, score, the previous version's score from the same run, route, date, cost), written by `python -m mos.cli agents-eval`; the suite fails when an active version has no record for its exact definition, scores under 80%, or scores below its previous version. Only the three first versions, activated before evals existed, are exempt (`UNEVALUATED`), until a provider key allows a live run. The fingerprint hashes `status` as `draft` whatever it is: promoting an evaluated draft changes only its lifecycle, so its lock entry and eval record still name it (the three exempt versions were re-locked once when this came in, 2026-12-14).

## 8. Anti-patterns we forbid
- Free-form agent-to-agent chat. Agents communicate through typed task outputs on the workflow graph.
- Agents deciding their own permissions or budgets.
- LLM-computed arithmetic for any KPI.

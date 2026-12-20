# Cost Model

Status: Phase 0 draft v0.1. **All unit prices must be confirmed at implementation; they change often.** This doc defines the cost structure and how it is tracked, plus order-of-magnitude planning assumptions to be replaced with measured data.

## 1. Cost categories tracked (per org, brand, department, campaign, workflow)
LLM tokens · image generation · video generation · audio/TTS · embeddings · research (search APIs, SEO data providers, crawling) · platform API fees (e.g. X pay-per-use, WhatsApp per-message charges) · infrastructure (compute, DB, storage, egress, Temporal) · third-party SaaS (IdP, observability, ESP).

## 2. How cost is captured
- Model gateway writes `model_usage` with price-table version → exact cost per call (built in P2: one row per provider attempt, cost in integer nanos per ADR-018, prices in `apps/api/src/mos/model_gateway/prices.v1.yaml` with their source and date).
- **Attribution (built in P2, backlog 2.7.1):** each `model_usage` row also records what it is attributed to, written by the gateway at call time: `department` and `agent_ref` (the agent definition), `task_id`, `workflow_instance_id` and `workflow_key` (the workflow definition). The agent runtime passes these for every agent call; agent tasks run by the agents pool add the workflow. A call made outside an agent (none in the product yet) has no attribution and is reported as its own line, never spread over the others.
- **Images (built in P4, backlog 4.2.4):** image generation goes through the model gateway's `MediaGateway`, which writes one `model_usage` row per provider attempt with task type `media.image`, no tokens, and the route's price per image from a versioned table (`media_prices.v*.yaml`, exact nanos; only a made image is billed). The same quotas and per-call spend limits apply: a route whose price is more than what the call has left is not tried. The provider for customers is Stability AI on Amazon Bedrock (OD-16, ADR-025; price table v2 from the AWS Price List API, us-west-2): Stable Diffusion 3.5 Large $0.08 an image, Stable Image Core $0.04 when the first is unavailable. Video (Luma Ray2 on Bedrock) is priced per second: $1.50 at 720p and $0.75 at 540p, so a 5-second 720p clip costs $7.50 and a 9-second one $13.50. Edits of a picture the brand keeps (Stability AI Image Services on Bedrock, price table v3, task type `media.image_edit`): removing the background and inpainting cost $0.07 an output image each. Local/CI use a deterministic fake priced for tests.
- **Cost report (built in P2):** `GET /orgs/{o}/costs` sums the ledger for a period of UTC days, grouped by department, agent, workflow, task type, model, brand, requester or day, per currency, in exact nanos. Every ledger row counts once in every grouping, so the lines of any grouping add up to the totals, and the totals are the ledger's sum for the period (the backlog acceptance, tested in `tests/test_cost_attribution.py`). The Costs page (`/o/{o}/b/{b}/costs`) shows it with the spend limits. Campaign attribution waits for campaigns (P5); media, platform-fee and infrastructure costs join the report when they are captured.
- Media providers: cost per job stored on `asset_version.cost_minor`.
- Platform API fees: connector reports billable units per call.
- Infra: allocated monthly by usage share (CPU-seconds per org from worker metrics, storage bytes per org prefix).
- Rollups: cost per approved asset, per published post, per campaign, per objective.

## 3. Value-justification check (PRD §25)
Before expensive work (video, large research sweeps), the planner estimates cost and compares with the campaign's planned value band (from objective priority and budget share). If estimated cost > configured ratio (default 10% of the campaign's content budget for a single asset) → needs approval or cheaper path (reuse, static variant).

## 4. Cost controls
Model routing by task tier (cheap models for classification/extraction, strong models for strategy/QA), prompt caching, embedding cache, asset reuse via hash/perceptual hash, batch APIs for non-urgent jobs, per-org daily AI budget (a `budget` of scope `ai_production` through the same ledger as ad spend), per-workflow token caps.

Built in P2 (backlog 2.1.3): per-organization **model spend quotas**, a daily and a monthly limit in US cents (platform defaults $25 a day and $500 a month, placeholders until plan pricing, OD-03; owners change them). Spend is the `model_usage` ledger since the UTC period start. Once spend reaches a limit, the gateway refuses calls with a typed `QuotaExceededError` before calling any provider. The check is not a reservation, so calls already running can pass the limit by their own cost; reservations arrive with the budget ledger (P7), which these quotas will move onto as `ai_production` budgets.

Also built in P2: a **per-call spend limit** for agent executions. The gateway lowers each attempt's `max_tokens` so that a conservative bound on the prompt plus the output cannot cost more than what is left of the limit, and makes no attempt that cannot fit (ADR-018 addendum).

## 5. Planning assumptions (placeholders, to measure in P2–P4)
| Driver | Assumption per active brand per month |
|---|---|
| Posts planned | 60–120 across channels |
| Master contents | 15–30 |
| LLM calls | 3k–10k (planning, writing, QA, analysis) |
| Images generated | 100–300 |
| Short videos generated | 5–20 (largest variable cost) |
| Research sweeps | daily light + weekly deep |
These feed a spreadsheet model (to be built in P2 with real price tables) giving cost per brand per month by tier, which informs SaaS pricing (OD-03).

## 6. Pricing (OD-03, approved by the owner 2026-12-19)
The owner approved launch prices set low to win the first users. The price list is data: `apps/api/src/mos/plans/price_list.v1.yaml`, read and checked by `mos.plans.price_list` (integer paise, before 18% GST). A published version never changes; new prices are a new file and version.

| | Pay as you go | Starter | Growth | Scale |
|---|---|---|---|---|
| Price a month (INR, before GST) | none; credit packs | 1,999 | 5,999 | 14,999 |
| Credits a month | what is bought | 2,000 | 6,500 | 18,000 |
| Autopilot (scheduled work) | no | yes | yes | yes |
| Brands / people / posts a month | 1 / 1 / 15 | 1 / 2 / 30 | 3 / 5 / 100 | 10 / 15 / 300 |

Credit packs: 999 for 1,000, 2,499 for 2,750, 4,999 for 6,000; valid 12 months; subscribers get 10% more. Yearly billing charges 10 months. Trial: 14 days of Growth, 500 credits, no video, no card.

Credits per action: post 60, another channel's version 15, image 20, monthly plan / research report / weekly review 60, drafted reply 12, assistant question 10, 5-second video 700 (540p) or 1,400 (720p). Publishing, scheduling, reading results and connecting accounts cost none.

**Cost basis** (96 INR to the dollar, a planning rate): one agent call cost $0.048 on average over the 72 eval cases in `agents/eval_results.json` ($3.45 in total, all on Claude Opus 5.5), about 4.60 INR; an image $0.08 (7.70 INR); video $0.75 a second at 540p and $1.50 at 720p (360 and 720 INR for 5 seconds). A credit spent on text or images costs about 0.40 INR and on video 0.51 INR. WhatsApp message fees and ad spend are paid by the customer to Meta and Google on their own accounts, with no markup.

**Estimates, not measured:** about five agent calls for a finished post, customers using about 60% of their credits, and hosting of 400 to 2,000 INR per customer a month (the app is not on AWS yet). With them the margin at typical use is 54% (Starter), 59% (Growth) and 56% (Scale); with every credit used 38%, 41% and 37%; with every credit spent on video 27%, 29% and 23%. The credit list must be checked against a month of real use (the Costs page) before a public launch.

**Built:** the price list and `python -m mos.cli plans-sync --actor <who>`, which adds the list's plans to the plan catalogue as `payg_v1`, `starter_v1`, `growth_v1` and `scale_v1` with the limits the app enforces today (people, brands, posts and AI spend a month). Until the credit balance exists, each plan's monthly AI spend limit is a safety cap: the worst case cost of its credits (all video), $11, $35 and $96, and $32 for pay as you go (its largest pack). **Credit ledger (built, backlog 9.2.4 part 2, migration 0245):** `mos.plans.credits` keeps `credit_entry`, append-only. An organization is metered only when its plan comes from the price list (`starter_v1` and so on); for any other plan nothing is counted or refused. The plan's credits are granted once per UTC calendar month (on the first read or spend of the month) and end with it; packs, the trial and adjustments are granted by the operator (`POST /admin/v1/tenants/{org}/credits`) until payments exist. `credits.spend(action, key)` pays the price list's price from the grants that end soonest first, once per key, and refuses with 409 `credits_exhausted` when the balance cannot pay for all of it. The balance is always the ledger's sum. `GET /orgs/{o}/credits` shows it.

**Charged today (9.2.4 part 3a), only for organizations on a price list plan:** pictures, picture edits and video, in the one place every one of them is made (`MediaGateway`). A picture or edit needs 20 credits before any provider is called (409 `credits_exhausted` otherwise) and is paid when it is made, so a refused or failed picture costs nothing; a studio picture with a scene is two edits (cut out, then paint), so 40. A video is paid before the provider is asked, 700 (540p) or 1,400 (720p) credits for each started 5 seconds (a 9 second video is two), and `credits.refund` gives it back, once, when the provider refuses the start or the video fails; refunded credits end when the grant they came from ends. A video job that cannot be paid ends as `over_budget` with reason `credits_exhausted`. Known limits: the check before a picture holds no lock, so two pictures racing for the last 20 credits can both be drawn and the second is then refused unpaid (our cost, a few rupees); a caller that rolls its transaction back after a picture was made rolls the spend back too.

**Text work (9.2.4 part 3b), same organizations:** a post is paid (60) when its content production is asked for, and given back if the production ends `failed` (one that ends `escalated` after its review cycles left a draft for a person, so it stays paid). Channel versions are paid (15 each) when an adaptation production is asked for; the first version of a post is in the post's price, so the first production of a master content that has no earlier one (other than failed) pays for one format fewer. One succeeded run of a planning, research, SEO, ads or analysis agent is a report (60), of the reply writer or the sales assistant a reply (12), of the assistant a question (10): the balance is checked before the model is asked and the run is paid when it succeeds (`mos.agents.runtime.CREDIT_ACTION`; a test makes every agent priced or free on purpose). Free: the copywriter, social writer and Brand Guardian (inside the post), sorting incoming comments, and reading a website during setup. Evals are never charged. A refused task is blocked with "There are not enough credits left for this work."; the assistant says so in its reply. Interpretation to confirm against real use: one agent run is one "report", so a month plan that needs several runs costs several reports.

**Plan features (9.2.5, built):** the price list names what each plan includes beyond planning, content, calendar, publishing, website and search, and results: `campaigns` (email and WhatsApp campaigns), `ads`, `insights` (competitor watch, review replies, the weekly review) on Growth and Scale; `team_tools` (custom roles, saved reports, data export) on Scale; `autopilot` on every monthly plan. `mos.plans.features.require` refuses with 403 `plan_feature_missing`, naming the plan and the plans that include it, where the work starts: creating an email campaign or WhatsApp broadcast, drafting or launching an ad campaign, adding a competitor watch, replying to a review, making the weekly review, creating a saved report or custom role, asking for a data export, creating a scheduled task. On a plan without autopilot a task made earlier stays and its scheduled runs are skipped (`plan_no_autopilot`); "run now" still works. Nothing already made is removed, and organizations on plans outside the price list keep everything. Data export is held for Scale by the owner's decision of 2026-12-20 (a new export only: exports made earlier stay downloadable, and deleting the organization works on every plan). Autopilot here means scheduled tasks; autonomy levels for approvals are unchanged.

**Not built:** a billing month that starts on the day of payment instead of the calendar month, and the difference in credits when a plan changes mid month; charging and GST invoices (9.2.3; OD-20 decided 2026-12-19: Razorpay); a pricing page.

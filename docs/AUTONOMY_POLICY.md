# Autonomy Policy

Status: Phase 0 draft v0.1.

## 1. Levels
| Level | Name | What the AI may do | Gateway behaviour |
|---|---|---|---|
| L1 | Advisory | Recommend only | Execution actions denied; proposals stored |
| L2 | Assisted | Prepare complete actions (drafts, ad drafts, scheduled-but-held posts) | Creates action in `awaiting_approval`, human must trigger |
| L3 | Approval-based | Execute after named-role approval | `needs_approval` every time |
| L4 | Routine autonomous | Execute actions classified **routine** within thresholds; non-routine → approval | `allow` if routine + within policy |
| L5 | Strategic autonomous | Execute routine and non-routine actions within policies and budget ceilings, incl. strategy revisions | `allow` within policy; ceilings, governance, and "always-human" list still apply |

Default for every new org: **L1 everywhere**. Raising a level requires Owner/Admin, MFA re-auth, and an acknowledgement screen listing the concrete actions unlocked.

## 2. Configuration granularity
Key = (organization, brand?, department, channel?, action_type). Most-specific match wins; if any enclosing scope is lower, the **lower level wins for financial and public-facing actions** (safety-biased resolution). Stored as versioned `autonomy_setting`.

## 3. Action type catalogue (initial)
| Action type | Public-facing | Financial | Routine definition (for L4) |
|---|---|---|---|
| content.publish | ✔ | | QA passed, uses only approved claims, scheduled within planned calendar, not sensitive topic |
| content.edit_published | ✔ | | typo/format fixes only |
| content.delete | ✔ | | own post, within 24h, flagged error |
| community.reply | ✔ | | intent ∈ {FAQ, thanks, routing}, sentiment not negative-high, no legal/medical/financial terms |
| community.hide_comment | ✔ | | spam/abuse classifier ≥ threshold |
| email.send | ✔ | | consented list, approved template |
| whatsapp.broadcast | ✔ | ✔ | Meta-approved template, recorded opt-in for every recipient, within per-day message budget; first broadcast on a new number always human |
| whatsapp.reply | ✔ | | inside service window, same rules as community.reply |
| whatsapp.template_submit | | | submits approved creative (QA passed) as a message template for Meta's review; no customer sees it, and only a template Meta approves is ever sent |
| website.content_update | ✔ | | non-protected page, staged diff validated |
| website.publish_new_page | ✔ | | blog posts only |
| website.sitemap_submit | | | resubmits the site's sitemap to Search Console after a new page went live (backlog 6.9.4); asked as the person who asked to publish the page |
| website.indexnow_notify | | | tells IndexNow a new page's address, the site's key file put on the site first (backlog 6.9.4); asked as the person who asked to publish the page |
| ads.create_campaign | ✔ | ✔ | never routine (always approval below L5) |
| ads.pause | | ✔ | a safety action: no pause or suspension refuses it; asked by a pause itself it needs no approval (§ emergency pause as built); otherwise pausing is always allowed at ≥ L2 when triggered by a policy rule |
| ads.resume | ✔ | ✔ | turns a paused campaign on again within its days and what its launch reserved (it states no new spend); a pause refuses it |
| ads.budget_change | | ✔ | change ≤ 20% and within campaign/channel/day budgets; as built (7.4.3) a person decides it, its request states `budget.change_percent` (the size of the change, rounded up) for policy rules, and its reservation replaces what the launch held for the days left |
| ads.creative_swap | ✔ | ✔ | creative already approved |
| ads.audience_change | ✔ | ✔ | within approved audience library |
| experiment.start | | ✔ | uses experimentation budget only |
| strategy.revise | | | L5 only; produces new strategy version, notifies owners |
| calendar.revise_future | | | entries > 48h ahead, before and after the change; at L5 too, a change within 48h needs a person |
| calendar.plan_month | | | never routine: a month of new entries from the CMO planner needs a person below L5 |
| integration.connect | | | never (always human, §4) |
| integration.revoke | | | never (always human, §4) |

## 4. Always-human list (any level)
Legal threats, regulator or press inquiries, crisis events, replies involving health/safety/financial advice, refund/compensation promises, content naming individuals, changes to governance (policy, autonomy, budgets, pause), integration connect/revoke, protected website zones, first-ever publish on a new channel account, first-ever spend on a new ad account.

Protected website zones as built (P6, backlog 6.1.1) are stricter than always-human: the product never writes them, for an agent or a person, at any level. A change that touches one is refused with `protected_zone` before it reaches the gateway (`mos.website.zones`: defaults in code that cannot be removed, the CMS's own, and zones the brand adds with `governance.manage` and a recent second factor), and the CMS connector refuses it again. A person changes those pages in the CMS itself.

WhatsApp replies as built (P6, backlog 6.6.3) are `whatsapp.reply` (departments community and organic_social, public-facing), asked as the person who wrote the reply, like `community.reply`, so a pause, a policy rule or an approval holds it the same way. The window is checked in code, not by the gateway: a reply is refused once 24 hours have passed since the customer's newest message, and an attempt after that fails before the gateway is asked. The customer's number never enters the request: the engine gives it to the connector worker for the one call.

Site changes as built (P6, backlog 6.1.4) go out as `website.content_update` or `website.publish_new_page`, requested as the person who asked to publish an approved change (the change was approved by someone other than its writer first), so the gateway applies that person's permissions, pauses and policy rules, and a rule can still ask for an approval. A rollback is a `website.content_update` of its own through the same gateway, requested as the person who asked for it, or, when a change does not verify, as the person who asked to publish that change. The zones are checked again before every attempt.

Found at once as built (P6, backlog 6.9.4): a new page counts as published only once the CMS's own sitemap, read back in the same execution, lists it with its `lastmod`; the product never writes a sitemap or `robots.txt` (both stay protected zones). Then, within the same attempt, it asks the gateway as the person who asked to publish for a `website.sitemap_submit` per linked Search Console account (key `site-change:<id>:sitemap:<account>`) and a `website.indexnow_notify` on the CMS account (key `site-change:<id>:indexnow`), so a pause or a policy rule stops them like any other action. They open no approval: a refused or held one is recorded as `held` with the reason, and one that fails as `failed`; neither undoes the page, and neither is tried again (Google reads sitemaps on its own, IndexNow is a hint). Each outcome is a `site_change_follow_up` with an audit event.

Internal links as built (P6, backlog 6.10.1): no new action type. Code proposes links to a new page once it is live (relatedness and anchor text decided in code, never by a model) and stores them as proposals; nothing changes on the site. A person makes a proposal a site change draft of the source page, which is checked, approved by someone other than its writer and sent as `website.content_update` through the gateway like any other page update. Protected zones are checked when proposing, when drafting, when approving and when publishing.

## 5. Thresholds (defaults, per org editable within platform bounds)
- Budget change auto-limit: ±20% per campaign per 24h; ±10% of channel monthly budget per week.
- Min data for optimization: ≥ 1,000 impressions and ≥ 30 conversions (or clicks for traffic objectives) per arm, and past platform learning phase.
- Cooling-off: no repeat change on same entity within 72h unless safety pause.
- Public replies auto-limit: max 50/day/channel at L4.

## 6. Promotion criteria (recommendation shown to owner, never automatic)
A department/channel becomes eligible for a higher level after 30 days at current level with: human override rate < 5%, QA first-pass ≥ 85%, zero policy incidents, publishing success ≥ 99%. Eligibility is a suggestion; the human decides.

## 7. Demotion
Automatic one-level demotion (and notification) on: policy incident, spend discrepancy above threshold, two consecutive verified negative outcomes for autonomous actions of the same type, or token/integration anomalies.

**As built (P8, backlog 8.4.2, `mos.governance.demotion`).** Deterministic code, no model. Each incident lowers the effective level by exactly one at each place it concerns, a full scope (brand, department, channel, action type), with a new `autonomy_setting` recorded as set by `system` (`set_by_type = 'system'`, `set_by` NULL) and the reason. A full-scope setting is the most specific one, so the place resolves to exactly that level; the change is checked with the autonomy preview first and never raises any place (a place where one level down would raise another is lowered further, which can only happen where the channel is unset); L1 is the floor. Each incident is handled once: `autonomy_demotion` is unique per (organization, trigger kind, trigger record), so a retried activity or a twice-delivered event changes nothing. Owners are told with `governance.autonomy.demoted` on the organization's event stream (only when something was lowered) and an audit event; `GET /orgs/{o}/governance/autonomy/demotions` lists them. Raising a level again stays a person's decision with the preview, acknowledgement and MFA step-up (§1).

| Trigger | Defined as | Places lowered |
|---|---|---|
| `policy_incident` | An agent asked for an action that an active deny rule of the organization's policy refused (gateway step 5). The gateway kept it from running, but the agent tried what the organization forbids; this is the smallest honest definition until content QA findings after publication exist. A person's denied request is not an incident. | The request's department, channel and action type |
| `spend_discrepancy` | A spend check alerted: a day's spend on an ad account went past the organization's threshold (7.5.1), once per account and day | Every paid financial action except the safety action `ads.pause` (stopping is never slowed), on the account's channel, for each department that may request it |
| `negative_outcomes` | The second verified negative outcome in a row (`met` false, not `unavailable`) of ad decisions of one action type, brand and channel that an agent asked for and that ran without a person (`requester_type = 'agent'`, decision `allow`). Unavailable outcomes neither count nor break the run; a miss counted in one pair does not start the next | That action type on that channel |
| `integration_anomaly` | An integration's sign-in expired (in a sync or an execution) | Every action the account's connector can run, on its channel |

Not built: "repeated errors" as an anomaly (no per-account error count is kept yet), and outcomes of optimization decisions (8.2.3), which feed the same trigger once they exist.

## 8. Gateway v1 as built (P2, backlog 2.4.1)
The catalogue above is code in `apps/api/src/mos/governance/catalog.py`; the decision is the pure function `governance/gateway.py::evaluate`, covered by a matrix test over every action type, requester and level (`tests/test_action_gateway.py`). A new action type changes both this document and the catalogue.

| Action type | Departments that may request it | Permission a person needs |
|---|---|---|
| content.publish, content.edit_published, content.delete | organic_social, website_seo | actions.execute |
| community.reply, community.hide_comment | community | actions.execute |
| email.send (batched: one decision per campaign, one execution per batch), website.content_update, website.publish_new_page, website.sitemap_submit, website.indexnow_notify | website_seo | actions.execute |
| whatsapp.broadcast | organic_social | actions.execute |
| whatsapp.template_submit (asked again as the same person for each attempt after one whose answer was lost) | organic_social | actions.execute |
| whatsapp.reply | community, organic_social | actions.execute |
| ads.* (`ads.create_campaign` asked again as the same person after a lost answer found not made, or a hold that lapsed) | paid_media | ads.manage |
| experiment.start | experimentation, paid_media | ads.manage |
| strategy.revise | executive_strategy | objectives.write |
| calendar.revise_future | content_strategy | actions.execute |
| calendar.plan_month | executive_strategy | planning.write |
| integration.connect, integration.revoke | governance | integrations.manage |

Order: pause → catalogue (known type, allowed department) → integration → authority → autonomy (agents only) → policy → budget. The first deny wins; approval requirements collect and give `needs_approval`. A repeated idempotency key returns the first decision before anything is evaluated; the same key with different content is refused.

Paid campaign launches as built (P7, backlog 7.4.2): an `ads.create_campaign` is asked for by a person with `ads.manage` who launches a draft whose policy checks all pass (ad account active as the platform reports it, creative approved, its newest QA passed, first day not past); the gateway decides then, as that person, and holds the most the campaign can cost by the platform's rules in every budget around it. The platform's campaign is made paused with its own cap no higher than the hold, read back, turned on and verified. When an answer is lost, the ad account is read for the campaign's tag before anything is sent again: found, the unknown outcome is settled from the read and its hold kept; not found, it is settled as not made, its hold freed, and the next attempt is a new request asked as the same person, so a lost answer never holds the budget twice. A refusal by the gateway, an approver or the platform leaves a draft with the reason (its launch decision kept as rejected or failed, a new one proposed). After a launch only a pause or a resume changes the campaign while the platform learns (`learning_until`, 7 days from its first day on both twins; 409 `learning_period`). **Pausing and resuming as decisions (7.4.3, as built):** a person with `ads.manage` decides to pause an active campaign or resume a paused one with a rationale, data refs and an expected outcome, like a launch; the gateway decides as that person (`ads.pause` or `ads.resume`) and the platform's campaign counts as changed only once it reads back as decided. One change is in flight per campaign; a lost answer is asked again as a new request after the worker reads the campaign. Decisions by agents come with the paid media agent (7.4.4). **First-ever spend on a new ad account (§4) as built:** when an agent asks for a spending `ads.*` action on an ad account where no spending `ads.*` action has succeeded yet (or names no account), the gateway adds `first_spend` and the request waits for a person's approval, at L5 too; a person's own request is that person's.

WhatsApp broadcasts as built (P6, backlog 6.6.2): a `whatsapp.broadcast` is asked for by a person with `actions.execute` for a draft whose template Meta approved and which was made here from approved creative (marketing or utility); its recipients are the contacts with a recorded WhatsApp opt-in, not suppressed, chosen then. Its `payload.spend` is the most it can cost by Meta's rates (every message delivered at its dearest rate, UTC days from today to 30 days after the last batch may go), held in every enclosing budget. The per-day limit is Meta's messaging limit, which every batch keeps to. **First broadcast on a new number (§4) as built:** when an agent asks for a `whatsapp.broadcast` on a WhatsApp account where none has succeeded yet, the gateway adds `first_spend` and the request waits for a person's approval, at L5 too.

Emergency pause as built (P7, backlog 7.8.1): a pause or suspension refuses every action in its scope at the gateway (`paused`, `organization_suspended`) and again when the connector worker redeems a token (409 `paused`), except **safety actions** (`ActionType.safety`; today only `ads.pause`). A pause asked to "also pause platform campaigns" (`pause_platform`, at activation, at break-glass, or by asking the same scope again with it on) starts the CampaignPause workflow: for every active ad campaign in its scope (organization, brand, the `paid_media` department, the campaign's channel or its planning campaign) it asks the gateway for an `ads.pause` as the pause itself (requester type `pause`, ref the pause id). A pause requester may ask only for safety actions (`pause_safety_only`); policy rules and approvals do not apply to it, because the person who activated the pause already decided. Each campaign is asked once per pause (key `ads-pause:<pause>:<campaign>:<n>`; a new attempt only after an unknown answer or a rate limit, and then the worker reads the campaign before sending again); it counts as paused only when the platform reads it back paused. A campaign the pause could not pause stays active with the reason, said once. Releasing a pause resumes nothing: a resume is a decision (7.4.3).

Hard budgets reached by spend (P7, backlog 7.5.2): the gateway never reserves past a hard budget, but the platforms' reported spend can still reach it (a platform delivering more than it was told, a campaign made in the ad account, a budget tightened after its campaigns were reserved). Once what they reported in a hard budget's window reaches its limit, the budget asks for an `ads.pause` of every active campaign under it, as itself (requester type `budget`, ref the budget id, key `budget-stop:<stop>:<campaign>:<n>`). Like a pause it may ask only for safety actions (`budget_safety_only`), and policy rules and approvals do not apply to it: the owner set the hard limit. While the budget stays as it was reached, a person cannot resume a campaign under it in that window (409 `budget_reached`); the owner raises it first (`budget.manage`, step-up). Soft budgets only count.

Replies as built (P5, backlog 5.6.2 part 1): a `community.reply` is asked for only by a person, who writes it in the community inbox; the reply workflow submits it to the gateway as that person (department `community`, the comment and account in `target_ref`) with their permissions when it is sent, so pauses and policy rules apply and a `require_approval` rule holds it for someone else's approval. A comment that names an always-human topic (`escalation_terms@1` in `mos.community.escalation`, decided by code) is therefore only ever answered by a person. Agents only suggest (5.6.1 part 2 and 5.6.2 part 2, built): the community manager (`d9.community_manager`, no actions) is given only comments nobody has sorted, never an escalated one; it may escalate more, and code drops a suggested reply that names an always-human topic. Its suggested reply fills the inbox's Reply box, and the person who sends it is the one who requests `community.reply`.

Edits and deletes of published posts as built (P5, backlog 5.3.3): a `content.edit_published` or `content.delete` is asked for only by a person, on a post published by API; the change workflow submits it as that person (department `organic_social`, the publication and account in `target_ref`) at send time, so pauses and policy rules apply. An edit only sends the text of a newer approved version of the post's adaptation with the same media, after its pre-publish QA, so the routine rule "typo/format fixes only" is met by the approval of that version, not by the gateway reading the text.

What v1 does not do yet, and how it fails safe:
- **Routine checks** are code in the module that submits the action, passed to `governance.service.submit(routine=...)`. Only `calendar.revise_future` has one so far (the entry is more than 48 hours ahead before and after the change, checked by the calendar); for every other type nothing is routine and L4 behaves like L3 (approval). Action types marked `routine_only` (just `calendar.revise_future`) need routine to run without a person at L5 as well.
- **Calendar proposals (3.5.3)**: an agent's calendar change that the gateway does not allow is not put in the generic approval queue (`submit(open_approval=False)`); it waits on the entry as a proposal that a person who can edit the calendar (`planning.write`) accepts or rejects.
- **Budget** (as built, 7.1.2): a spending action (`ads.create_campaign`, `ads.budget_change`, `whatsapp.broadcast`, `experiment.start`) states the most it can cost (`payload.spend`: currency, its days in the platform account's time zone, a total and, where the platform's rules give them, a most per day and per month); its estimated cost is that total. The step runs only for a request every earlier step lets by. It holds the most the spend could cost in every window of every active budget in its currency that encloses it (the organization's, the brand's, the channel's, the planning campaign's). Refused: `spend_unknown` (not stated or unreadable), `no_budget` (no budget in its currency encloses it), `budget_exceeded` (a hard budget would pass its limit in a window; the reason names the budget, the window and what is left). Passing a soft budget adds `over_soft_budget` to the approvals. Holds are committed when the action runs, released when the platform refuses it, a person rejects it or its approval expires, and stop counting 24 hours after the action may run (allowed, or once its approval could have been given) if it never ran; a lapsed hold stops the action (409 `budget_hold_expired`). Since 7.1.3 what a window has used also counts the spend ad platforms report: for each campaign the larger of what its reservations hold and what it spent, and all of what a campaign nobody reserved for spent, so a campaign made on the platform, or one spending past its reservation, uses the budget up as it spends.
- **Policy rules** (2.4.4): one typed rule set per organization, versioned as a whole (`policy_version` = `v<n>`, or `none` before the first). Conditions: `cost_above`, `outside_hours`, `contains_terms`, `number_above`; effects `deny` or `require_approval`; scope by action type, department, channel and brand. A rule in `dry_run` mode is recorded on the decision (`policy_dry_run`) and changes nothing. Conditions fail safe: a missing field, a cost in another currency, or no estimate for an action that spends counts as matching. Rules apply to people and agents alike. Routine rules for L4 are not expressible yet, so L4 still behaves like L3.
- **Integrations and agent delegation** come from the connector registry (2.5.1) and agent definitions (`actions_requested`, 3.5.3). An agent version that lists nothing is delegated nothing, so every action it would request is denied (`not_delegated`).
- **Approvals**: each `needs_approval` decision opens an approval bound to the payload hash, decided by a person with `approvals.decide` who did not make the request, within 48 hours. It executes only the approved content; different content voids the approval and needs a new request. The `ApprovalWait` workflow expires it at the deadline. Escalation before expiry is not built yet.
- **Changing autonomy (built, 2.4.3):** the Autonomy page and `PUT /orgs/{o}/governance/autonomy`. Resolution is one pure function (`mos.governance.autonomy`) used by the gateway and the preview. Before a change, `POST …/autonomy/preview` lists every place whose effective level moves, with what agents may do before and after (advisory, prepare, approval, routine, autonomous) and whether it unlocks more. Places that no setting singles out are listed once ("all brands", "every channel", or "other …" when some have their own level); always-human actions are never listed. A change that raises any effective level needs the preview's hash (409 `acknowledgement_required`, or `preview_outdated` when levels changed since) and MFA step-up; the page also asks the person to tick that they read what it unlocks. Lowering applies at once. Setting a scope's current level again changes nothing. Owners and admins with access to every brand set any scope; brand-limited admins set only their brands' scopes. Agents never change levels. Removing a setting (back to inherited) is not built: set the level instead.
- `ads.pause` as an automatic safety action at L2+ needs policy rules to trigger it; until then it follows the normal levels.

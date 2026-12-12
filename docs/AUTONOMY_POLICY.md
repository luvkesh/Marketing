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
| website.content_update | ✔ | | non-protected page, staged diff validated |
| website.publish_new_page | ✔ | | blog posts only |
| ads.create_campaign | ✔ | ✔ | never routine (always approval below L5) |
| ads.pause | | ✔ | pausing is always allowed at ≥ L2 when triggered by a policy rule (safety action) |
| ads.budget_change | | ✔ | change ≤ 20% and within campaign/channel/day budgets |
| ads.creative_swap | ✔ | ✔ | creative already approved |
| ads.audience_change | ✔ | ✔ | within approved audience library |
| experiment.start | | ✔ | uses experimentation budget only |
| strategy.revise | | | L5 only; produces new strategy version, notifies owners |
| calendar.revise_future | | | entries > 48h ahead |

## 4. Always-human list (any level)
Legal threats, regulator or press inquiries, crisis events, replies involving health/safety/financial advice, refund/compensation promises, content naming individuals, changes to governance (policy, autonomy, budgets, pause), integration connect/revoke, protected website zones, first-ever publish on a new channel account, first-ever spend on a new ad account.

## 5. Thresholds (defaults, per org editable within platform bounds)
- Budget change auto-limit: ±20% per campaign per 24h; ±10% of channel monthly budget per week.
- Min data for optimization: ≥ 1,000 impressions and ≥ 30 conversions (or clicks for traffic objectives) per arm, and past platform learning phase.
- Cooling-off: no repeat change on same entity within 72h unless safety pause.
- Public replies auto-limit: max 50/day/channel at L4.

## 6. Promotion criteria (recommendation shown to owner, never automatic)
A department/channel becomes eligible for a higher level after 30 days at current level with: human override rate < 5%, QA first-pass ≥ 85%, zero policy incidents, publishing success ≥ 99%. Eligibility is a suggestion; the human decides.

## 7. Demotion
Automatic one-level demotion (and notification) on: policy incident, spend discrepancy above threshold, two consecutive verified negative outcomes for autonomous actions of the same type, or token/integration anomalies.

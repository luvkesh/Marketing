# Application Sitemap

Status: Phase 0 draft v0.1. Diagram: `diagrams/07-navigation.md`. Phase column = first phase the page is functional (not a mock).

| # | Module | Routes (`/o/:org/b/:brand/...`) | Phase |
|---|---|---|---|
| 1 | Executive Command Centre | `/home` | P1 shell, P2 KPIs, grows each phase |
| 2 | Company & Brand Centre | `/company` (profile, products, markets, audiences, competitors), `/brand` (guidelines, claims, assets kit), `/knowledge` (docs, facts) | P1 |
| 3 | AI Workforce | `/workforce` (hierarchy), `/workforce/agents/:key` (config, executions, evals, cost), `/workforce/autonomy`. As built in P2: `/o/{o}/b/{b}/workforce` (the AI CMO and departments D1–D12 with their agents and this brand's runs and spend over 30 days) and `…/workforce/{agent id}` (activity, executions filtered by outcome with links to their workflow runs, the definition, instructions, versions with eval standing) and `…/workforce/{agent id}/runs/{execution id}` (one run: outcome, output, checks, tool calls, provenance, and each model call with its redacted transcript for owners, admins, approvers and analysts; backlog 2.3.6), and `/autonomy` (current levels, preview of a change with what it unlocks, acknowledgement and MFA step-up to raise; backlog 2.4.3), until the workforce hub exists | P2 |
| 4 | Research Hub | `/research` (findings, competitors, trends, sources), `/research/opportunities` | P3 |
| 5 | Strategy & Objectives | `/strategy` (current strategy, versions), `/objectives` (list, weights, targets) | P1 objectives, P3 strategy |
| 6 | Campaign Manager | `/campaigns`, `/campaigns/:id` (plan, assets, budget, performance) | P3 |
| 7 | Content Calendar | `/calendar?view=month|week|timeline|kanban|list` | P3 |
| 8 | Creative Studio | `/studio`, `/studio/content/:id` (master + adaptations, QA) | P4 |
| 9 | Digital Asset Library | `/assets`, `/assets/:id` | P4 |
| 10 | Publishing Centre | `/publishing` (scheduled, published, failed, assisted tasks), `/publishing/accounts` | P5 |
| 11 | Advertising Centre | `/ads` (accounts, campaigns, hero content, budgets, optimization log, experiments, controls) | P7 |
| 12 | Website & SEO Centre | `/web` (sites, audit, SEO, blog, landing pages, changes) | P6 |
| 13 | Community Centre | `/community` (inbox, reviews, sentiment, escalations) | P5 |
| 14 | Analytics & Reports | `/analytics` (executive, brand, engagement, commercial, ads, web, attribution, custom, provenance explorer). P2 base built: calculate any registry KPI for a period, realm and optional channel or source; `?calculation={id}` shows the stored result with its inspector | P2 base, P7 commercial |
| 15 | Experimentation & Learning | `/experiments`, `/learning` | P8 |
| 16 | Automation & Workflow Builder | `/workflows` (runs, DAG view) P2; `/workflows/builder` P8. As built in P2: `/workflows` lists the brand's runs by status, and `/workflows/{run}` shows the task graph by depth with each task's worker, dependencies, state and agent spend, and lets owners and admins pause and resume the run | P2/P8 |
| 17 | Approvals & Governance | `/governance` (approvals, policies, budgets, risk alerts, audit, emergency controls). As built: the approval queue is per brand at `/o/{o}/b/{b}/approvals`, the audit log at `…/audit`, and the policy rules at `…/policies` (current rules in words, trial-run results, version history; owners and admins with access to every brand add, change, enforce or trial-run and remove rules, each save a new version after a second factor), the emergency controls at `…/pauses` (active pauses with release, and pausing the organization, this brand, a department or a channel), until the governance hub exists. Every brand page shows a pause status pill in the sidebar that links there. `/o/{o}/stop` is the emergency stop (break-glass): any member pauses the whole organization after a second factor | P2 |
| 18 | Integrations & Administration | `/integrations` (the brand's connected accounts: connect, sync, disconnect; built in P2, brand-level because accounts belong to a brand), `/integrations/sign-ins/{id}` (after a platform sign-in such as Google: the accounts it can read, each connected on its own), and the app-wide `/integrations/callback` the provider returns the person to, `/settings` (users, roles, AI providers, billing, usage, security). As built in P1 (1.2.5): `/team` lists members and open invitations; owners and admins change roles, remove and restore members, invite someone (email, role, all or some brands) and copy the invitation link shown once, and withdraw invitations; the app-wide `/invitations/{org}/{invitation}?token=` is where the link leads: sign in, see the organization, role, brands and who invited you, and accept (only with the invited address). As built in P1 (1.7.2): `/export` (owners only, also in the navigation for owners only) asks for an export of all the organization's data after a second factor, shows each export's status, size, record count and SHA-256 (the page refreshes itself while one is being made), and downloads a ready one through a fresh 5-minute link. As built in P2: `/costs` shows model spend by department, agent, workflow, task type, model, brand, requester or day for this brand or the whole organization, with the daily and monthly spend limits (backlog 2.7.1), until `/settings` usage exists | P1–P9 |
| — | Org-level | `/o/:org/brands`, `/o/:org/settings` | P1 |
| — | Platform admin | separate app `/admin` | P1 minimal |

Global elements: brand switcher, ⌘K search (entities + commands), pause pill, approvals bell, activity feed, assistant drawer.

Rule: a route appears in navigation only when its backend is functional for that phase; earlier it is hidden (not a mock). Demo realm can populate functional pages with labelled simulated data.

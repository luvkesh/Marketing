# UI/UX Design System

Status: Phase 0 draft v0.1. Implemented in `packages/ui` (React + Tailwind + Radix primitives). Figma library optional (OD-14).

Storybook (built in P1, 1.3.1): `pnpm --filter @mos/ui storybook` (port 6006); `pnpm --filter @mos/ui build` writes the static site. Stories cover the colour tokens and every exported component. Each story is also a test (`pnpm --filter @mos/ui test`, Storybook's Vitest addon): it renders in Chromium in the light and the dark colour scheme and fails on any axe accessibility violation (`a11y.test = "error"`), in CI too. A new component needs a story. The first run found the destructive button's white text at 2.5:1 on the dark danger fill; it now uses `--color-danger-fg` (white in light, the dark surface colour in dark).

## 1. Principles
1. **Objectives over activities**: home screens lead with objectives, progress and decisions waiting, not task lists.
2. **Evidence on demand**: every KPI and AI decision has an inspector one click away.
3. **Honest states**: simulated, provisional, stale, estimated, unavailable each have a distinct visual treatment.
4. **Calm density**: enterprise-grade information density with clear hierarchy; no chatbot-first layouts.
5. **Control is always visible**: pause control and pending approvals reachable from every page.

## 2. Tokens
- Color: neutral scale (12 steps), brand accent (configurable per tenant within contrast rules), semantic: success, warning, danger, info; **data viz palette** separate from UI semantics (8 categorical, validated for color-blindness and both modes).
- Status colors: Draft (neutral), Planned/Scheduled (info), In progress (accent), QA/Awaiting approval (warning), Approved/Completed/Published-verified (success), Failed/Rejected (danger), Paused (neutral + stripe pattern).
- Type: Inter (UI), JetBrains Mono (ids, formulas). Scale 12/13/14/16/20/24/30/36. Tabular numerals for all metrics.
- Spacing 4px base; radius 6/8/12; elevation 3 levels; motion 150–250 ms, reduced-motion respected.
- Modes: light and dark from day one (tokens as CSS variables).

## 3. Layout
App shell: collapsible left sidebar (module nav), top bar (company/brand switcher, global search ⌘K, pause status pill, approvals bell, activity feed toggle, user menu), main content, optional right drawer (AI assistant / inspector). Responsive breakpoints 640/1024/1440; dense data tables collapse to cards < 1024.

## 4. Core components
Navigation: Sidebar, Breadcrumbs, Tabs, CommandPalette.
Data: DataTable (virtualized, column config, saved views), **MetricCard**, **MetricValue** (inline), Sparkline, TimeSeriesChart, ComparisonBar, FunnelChart, Heatmap (posting times), CalendarGrid, Timeline/Gantt, KanbanBoard, DAGViewer (workflows), DiffViewer (website/content versions).
As built (P2), TimeSeriesChart for one KPI (`components/trend-chart.tsx`): one series in `--color-chart-1` (#2f5bea light, #6b8cff dark, both checked for contrast and lightness on their surfaces), so no legend; 2px line, dots of 8px with a 2px surface ring; hairline gridlines in the border color with "nice" ticks that include zero; text in text tokens, the latest value labelled at the end of the line. Unavailable points are gaps, never zero. A bucket with data for only some of its days (an edge week or month) is drawn as a hollow dot on a dashed segment and says "Partial: data for N of M days". Crosshair and tooltip on hover and on keyboard focus (arrow keys, Home, End), announced to screen readers; the chart's accessible name summarises it, and a table view lists every point.
Inputs: Form primitives, **WeightAllocator** (see §6), BudgetInput (currency-aware), DateRange with timezone, PolicyRuleBuilder, AudienceBuilder (with blocked-attribute guard).
Feedback: Toast, InlineAlert, EmptyState, Skeleton, ErrorState with retry + trace id.
AI: **DecisionCard** (proposal, rationale, evidence list, expected outcome, approve/reject/modify), **ActivityFeedItem** (agent, action, why, result), AgentAvatar by department, AssistantDrawer (contextual, cites sources).
Governance: **PauseControl** (scope picker, confirmation), ApprovalQueue, AuditTrail, SimulatedBadge, ProvisionalBadge.

## 5. MetricValue rendering rules
| Classification | Treatment |
|---|---|
| measured | solid value |
| calculated | solid value, ƒ icon on hover |
| estimated | value ± interval, dotted underline |
| forecast | italic, "forecast" chip, horizon |
| proxy | value with "proxy for X" chip |
| unavailable | "—" with reason tooltip, never 0 |
Plus freshness dot (fresh / stale / provisional) and source logos. As built (P2): a freshness badge per source (Fresh green; Stale and Never synced amber; No freshness target neutral; unknown states shown as Stale) with a sentence on the last sync and the target, on the Integrations page and in the Inspector's sources, and a "Stale data" warning on a KPI result fed by a stale source. Click → Inspector drawer: definition & version, formula, inputs with source records, sync time, attribution model, limitations, trend.

## 6. WeightAllocator (objective weighting)
Based on the reference mock: sliders capture **raw importance**; a stacked bar shows the **live normalized split**; the footer shows "Raw total 280% → normalized to 100%" informationally rather than as an error, and Save always stores normalized weights. Includes: lock a weight, reset, per-objective floor constraint editor, version history, and a preview of which KPIs each objective uses. Accessible: sliders have numeric inputs, keyboard steps of 1/10.

## 7. Key page patterns
- **Executive Command Centre**: objectives strip (progress-to-target with evidence status), spend vs budget, pending approvals, alerts, upcoming content, activity feed, AI recommendations as DecisionCards.
- **Module index pages**: summary metrics → filters → table/board → detail drawer.
- **Detail pages**: header (status, owners, actions) → tabs (Overview, Assets, Performance, History, Audit).

## 8. Accessibility & i18n
WCAG 2.2 AA, focus visible, ARIA on charts (table fallback), min contrast 4.5:1, no color-only status. i18n via ICU messages; RTL-ready layout; locale-aware number/currency/date formatting.

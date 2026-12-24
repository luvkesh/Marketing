# UI/UX Design System

Status: Phase 0 draft v0.1. Implemented in `packages/ui` (React + Tailwind + Radix primitives). Figma library optional (OD-14).

Kit (2026-12-17, asked by the owner: "a good free open-source UI pack", modern, with movement, refined and functional): **shadcn/ui** (MIT) component patterns on **Radix Primitives** (`radix-ui`), copied into `packages/ui` and restyled with our tokens rather than installed, so they stay ours to change; **motion** (MIT) for movement; **Lucide** (ISC) icons; **tw-animate-css** (MIT) for enter and exit animations; `class-variance-authority` for variants. Notices in `packages/ui/THIRD_PARTY_NOTICES.md`.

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
- Spacing 4px base; radius 6/10/14/20 (`sm`/`md`/`lg`/`xl`); elevation: soft shadows `shadow-xs` and `shadow-sm` (cards, inputs), `shadow-md` (menus, tooltips), `shadow-lg` (panels), each with its own dark value.
- As built (2026-12-17): a calm neutral scale (page `#f5f6f8`, cards white, text `#15161c`; dark page `#131419`, cards `#1a1b22`) and an indigo accent (`#4f46e5`, dark `#8d95ff`) with a quiet wash, `accent-soft`, for the selected menu item and chosen options. Every text colour keeps 4.5:1 on the page, card and accent-wash surfaces, and each status colour on its own 10% tint (badges, alerts) on the page and card, in both modes; the Storybook tests check it. Chart tokens are unchanged.
- As built (2026-12-20, owner: "It should look like icloud.com"): Apple's greys and blue. Page `#f5f5f7` under a soft fixed wallpaper of blue, emerald and gold washes; cards white with a hairline and a soft shadow; text `#1d1d1f`, muted `#66666b`; links `#0066cc`; filled buttons `#0071e3` with white text in both modes (`accent-fill`). Dark: page `#0c0c0d`, cards `#1c1c1e`, fields `#2c2c2e`, text `#f5f5f7`, links `#4fabff`. Type is the system font first (SF Pro on Apple devices), then Inter. The top bar and menu are frosted (`mos-bar`), the selected menu item is a grey pill, view switchers made of links use `mos-segmented` (the chosen link carries `aria-current="page"`), buttons and fields are larger pills and rounded fields, and an empty state inside a card loses its second frame. The welcome, sign-in, not found and error screens share `WelcomeFrame` (`components/brand-mark.tsx`). The same contrast checks pass.
- As built (2026-12-20, owner: "still missing liquid glass like look, gradients", "the buttons also should be green+golden", "use a better font", one common CSS library): liquid glass (`mos-liquid`: see-through gradient fill, 26 px blur, bright rim, top shine) on cards, tiles, empty states, menus, sheets, the search dialog and the welcome card; a five-colour wallpaper (blue, violet, rose, emerald, gold); filled buttons are emerald glass with a gold rim and shine (white text 5:1 or more on every stop); type is Sora (modern sans, everywhere), Caveat (`mos-hand`, handwriting to circle a word or two) and Instrument Serif (`mos-premium`, premium titles), all OFL and self-hosted via Fontsource (owner, 2026-12-20 04:57Z). All styles live in `packages/ui/src` (`styles.css`, `css/app.css`, `css/calendar.css`, `css/setup.css`: the setup kit of question cards, picture tiles, chips, slider, progress rail and scan orbit) and are shown at `/css-lib`; `apps/web/app/globals.css` only imports them. Rule and check: CLAUDE.md "Design library", `apps/web/test/css-library.test.ts`.
- Motion: 150 ms for colour, border and shadow changes, 200–250 ms for things that move or appear (tooltips, panels, opening sections), with the `ease-soft` curve (quick start, soft landing). Movement explains a change (where a panel came from, which item is selected); nothing loops or moves on its own except a loading placeholder. `prefers-reduced-motion` turns all of it off: CSS transitions and animations through the base layer, and motion components through `MotionProvider` (`reducedMotion="user"`). Accessibility checks look at the settled state.
- Modes: light and dark from day one (tokens as CSS variables).

## 3. Layout
App shell: collapsible left sidebar (module nav), top bar (company/brand switcher, global search ⌘K, pause status pill, approvals bell, activity feed toggle, user menu), main content, optional right drawer (AI assistant / inspector). Responsive breakpoints 640/1024/1440; dense data tables collapse to cards < 1024.

As built (2026-12-17, `components/app-shell.tsx`, `components/sidebar-nav.tsx`, `lib/nav.ts`):
- **Sidebar**: the brand (initial, organization, name; a switcher when the organization has other brands) and a demo badge; Home and Approvals at the top; the other pages in seven groups with an icon each (Plan, Create, Reach customers, Results & money, Your business, AI controls, Settings). The group holding the current page opens by itself; the person's own opening and closing is remembered in the browser. Groups open and close with an animated height and the highlight slides to the current page. "Narrow the menu" leaves icons only (with tooltips); a group's icon widens it and opens that group. Under 1024 px the sidebar is a panel that slides in from the left behind a menu button and closes when a page is chosen.
- **Plain-word labels**, each keeping its earlier name and platform terms as search aliases (Goals for Objectives, Ideas for Opportunities, AI permissions for Autonomy, Rules for Policy rules, Review steps for Workflows, AI team for AI workforce, Connected accounts for Integrations, Activity history for Audit log, Results for Analytics, Approved statements for Approved claims, Comments & messages for Community, Media library for Assets, Customer groups for Audiences). Page headings match their menu label. Addresses are unchanged.
- **Top bar** (sticky, translucent): search (⌘K / Ctrl K), the pause status pill, Approvals with the number waiting (99+ past 99; no number when it cannot be read), the account menu (email, role, all brands, sign out). The voice guide switch (`components/voice-guide.tsx`, speaker icon) reads each page's plain-words guide aloud while on (browser speech, device voices first; fixed text from `lib/voice-guide.ts`, never the person's data); the choice is kept in a preferences cookie.
- **Main**: up to 80rem wide; each page fades in over 200 ms (CSS, so it works before scripts load; off with reduced motion). It fades rather than slides so nothing on a new page moves under the pointer.
- **Ask panel** (`components/assistant-drawer.tsx`, `components/assistant-chat.tsx`): "Ask" in the top bar or Ctrl J / ⌘J opens a right-hand Sheet with the person's current conversation for the brand (kept in a session cookie), suggested questions while it is empty, "New conversation" and "All conversations" (the Ask page). Replies render as plain text with a "Go to <page>" link for a destination and one card per request ("For you to confirm", time left, Confirm / Not now, then Done or Not done with the result sentence). Nothing runs without Confirm; a step-up setting is a link to its page. New messages fade in; the list scrolls to the newest (instantly with reduced motion); a polite live region announces replies.
- **Glossary** (`lib/glossary.ts`): plain words for Google, Meta and marketing terms (impressions, reach, CTR, CPC, CPM, ROAS, conversions, bounce rate, organic, SERP, position, Search Console, GA4, Meta Pixel, lookalike audience, ad set, campaign objective, CPL, CAC, Core Web Vitals and more), matched to KPI registry keys; `GlossaryTerm` shows the plain words with the platform's term on hover, focus or tap (used so far on the search query table and the Results page's KPI heading).

## 4. Core components
Navigation: Sidebar, Breadcrumbs, Tabs, CommandPalette.
Data: DataTable (virtualized, column config, saved views), **MetricCard**, **MetricValue** (inline), Sparkline, TimeSeriesChart, ComparisonBar, FunnelChart, Heatmap (posting times), CalendarGrid, Timeline/Gantt, KanbanBoard, DAGViewer (workflows), DiffViewer (website/content versions).
As built (P2), TimeSeriesChart for one KPI (`components/trend-chart.tsx`): one series in `--color-chart-1` (#2f5bea light, #6b8cff dark, both checked for contrast and lightness on their surfaces), so no legend; 2px line, dots of 8px with a 2px surface ring; hairline gridlines in the border color with "nice" ticks that include zero; text in text tokens, the latest value labelled at the end of the line. Unavailable points are gaps, never zero. A bucket with data for only some of its days (an edge week or month) is drawn as a hollow dot on a dashed segment and says "Partial: data for N of M days". Crosshair and tooltip on hover and on keyboard focus (arrow keys, Home, End), announced to screen readers; the chart's accessible name summarises it, and a table view lists every point.
Inputs: Form primitives, **WeightAllocator** (see §6), BudgetInput (currency-aware), DateRange with timezone, PolicyRuleBuilder, AudienceBuilder (with blocked-attribute guard).
Feedback: Toast, InlineAlert, EmptyState, Skeleton, ErrorState with retry + trace id.
Built in the kit (2026-12-17): Button (primary, secondary, ghost, danger, link; sm, md, lg, icon), Badge, Card, PageHeader, InlineAlert (with an icon per tone), EmptyState (optional icon), Field and form controls, Tooltip, Term, Disclosure, Sheet, Tabs, Skeleton, Kbd, FadeIn and MotionProvider. Each has a story checked by axe in light and dark.

### Progressive disclosure
Nothing on a page should overwhelm a first-time business owner, and nothing a marketer needs should be more than a click away:
- **Lead with the answer.** A page opens with what matters now (the goal's progress, what is waiting, the next step) in plain words; tables, formulas, history and settings come after it or behind it.
- **One level at a time.** Details sit behind a `Disclosure` ("Show details") or in a `Sheet` opened from the item, never in a second layer of nested toggles. Tabs split a detail page's sections (Overview first).
- **Plain words first, the platform's term on demand.** Labels use everyday words; `Term` keeps the platform's own name (CTR, ROAS, ad set) and a one-line explanation in a tooltip that opens on hover, keyboard focus or a tap.
- **Never hide state.** Pause status, demo data, stale or unavailable numbers and anything waiting for the person stay visible; only explanation and fine control are folded away.
- **Remember the person's choice.** An opened section or menu group stays open on the next visit where that helps.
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
Based on the reference mock: sliders capture **raw importance**; a stacked bar shows the **live normalized split**; the footer shows the raw total informationally rather than as an error, in plain words ("Your numbers add up to 280; they are scaled to make 100%"), and Save always stores normalized weights. Includes: lock a weight, reset, per-objective floor constraint editor, version history, and a preview of which KPIs each objective uses. Accessible: sliders have numeric inputs, keyboard steps of 1/10.

## 7. Key page patterns
- **Executive Command Centre**: objectives strip (progress-to-target with evidence status), spend vs budget, pending approvals, alerts, upcoming content, activity feed, AI recommendations as DecisionCards.
- **Module index pages**: summary metrics → filters → table/board → detail drawer.
- **Detail pages**: header (status, owners, actions) → tabs (Overview, Assets, Performance, History, Audit).

## 8. Accessibility & i18n
WCAG 2.2 AA, focus visible, ARIA on charts (table fallback), min contrast 4.5:1, no color-only status. i18n via ICU messages; RTL-ready layout; locale-aware number/currency/date formatting.

## Localization (backlog 9.4.1, part 1 built 2026-12-17)
- Words come from message catalogues in `apps/web/lib/i18n`: `en.ts` (English, India) is the source; `hi.ts` (Hindi) must have every key with the same `{placeholders}` (type checker and `test/i18n.test.ts`). Pages take text through `translator(locale)` and format with `formatNumber`, `formatMoney` (minor units, never floats) and `formatDay` (a time zone always given): counts and INR use Indian grouping (12,34,567; ₹1,23,456.78) in both languages, with Latin digits.
- The lint rule `mos-i18n/no-literal-text` (`apps/web/eslint-rules`) refuses words written in a localized page: JSX text and text props (`title`, `label`, `description`, `hint`, `placeholder`, `alt`, `submitLabel`, `pendingLabel`, `aria-label`). Localized pages are listed in `LOCALIZED` in `apps/web/eslint.config.mjs`; a page joins when it is converted, and new pages should be written that way.
- Localized so far: the public unsubscribe page, whose visitors have no account, in the language their browser asks for (`Accept-Language`, English by default).
- Hindi text is drafted by the AI and needs a native speaker's review. Brand and product names are never translated.
- Per-person language (2026-12-18, owner asked for language settings): Settings → Preferences (`/preferences`, itself a localized page) sets the `mos.locale` cookie (English (India) by default; the browser's languages are not used in the signed-in app). The root layout sets `<html lang>`; the menu (page and group names, `lib/i18n/nav.ts`; search still matches English names) and the account menu follow it. Hindi is offered as a preview and says so: the AI drafted it, a native speaker has not reviewed it, and other signed-in pages are still English until they are converted. Not built yet: the other signed-in pages, and formatting dates and amounts by the chosen language on those pages.

## Theme (light, dark, auto; 2026-12-18)
- Each person picks light, dark or auto (follow the device) on Preferences or in the account menu on every page. The choice is the `mos.theme` cookie (no cookie = auto), written in the browser and applied at once; the root layout renders `data-theme="light"|"dark"` on `<html>` from it, so the first paint is right on every page, including sign-in and the organization list.
- `packages/ui/src/styles.css` applies the dark tokens for `:root[data-theme="dark"]` and, under `prefers-color-scheme: dark`, for `:root:not([data-theme="light"])`. The two blocks must stay identical (`apps/web/test/preferences.test.ts`). Use the colour tokens only; never fixed colours such as `text-white` (a fixed colour breaks one of the modes). Website previews keep a white page, as the site has.

## Currency (2026-12-18)
- The organization's default currency (`organization.default_currency`, PATCH `/orgs/{id}`, owners and admins, audited as `organization.updated`) is set on Preferences. New budgets, ads, products and spending rules start in it (`defaultCurrency` in `lib/preferences-server.ts`). Saved amounts keep their own currency and nothing is converted (no exchange rates: missing is not zero).
- Where a new business is: the create form asks for its country (guessed from the browser's time zone, then its language, else India; `lib/countries.ts` `guessCountry`) and sends that country's currency and the browser's time zone when it is one of the country's, else the country's main zone (`zoneFor`). The brand's time zone is changed on Preferences (PATCH `/orgs/{o}/brands/{b}`, `brand.manage`, audited as `brand.updated`); times already planned keep their own zone.

## Icons and voice (2026-12-19)
- Icons are our own gold and emerald 3D set: WebP files in `apps/web/public/art/icons` (256 px, 64 px menu copies in `sm/`), generated in the owner's Figma account and cut out (README there). The landing page may use the same files by name. Only licensed, owned or self-made pictures may be added.
- `apps/web/lib/art.ts` maps menu groups, brand pages (by first path segment), setup steps and quick goals to an icon; a new brand page needs an entry (`test/art.test.ts` checks). Icons are decoration: `alt=""`, and the words next to them carry the meaning. Sizes: menu 28 px, tiles and cards 48 px, page titles 72 px, empty states 96 px, hero cards 88–112 px.
- Every brand page shows its icon beside the title and in empty states through `--page-art` (set by the app shell, drawn by `globals.css`); pass `art` to `EmptyState` for a different one.
- Voice: warm, confident and plain. Talk to the person ("your AI team"), lead with what is good or what to do next, no jargon, no hype, and never a claim the data does not back.

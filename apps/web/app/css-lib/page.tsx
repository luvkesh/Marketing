import "../landing.css";
import "@mos/ui/css/landing-story.css";
import "@mos/ui/css/landing-motion.css";
import "@mos/ui/css/landing-explainer.css";
import "@mos/ui/css/landing-tiles.css";

import {
  AiBadge,
  Badge,
  Button,
  buttonVariants,
  ChipChoice,
  ChipInput,
  SiteLogo,
  SitePicture,
  HintBubble,
  Orbit,
  PictureChoice,
  QuestionCard,
  RangeChoice,
  ScanChecklist,
  StepBar,
  StepRail,
  Card,
  Carousel,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
  CurrencyPicker,
  DateInput,
  Disclosure,
  EmptyState,
  Field,
  FieldGroup,
  InlineAlert,
  Input,
  OptionTiles,
  PageHeader,
  Segmented,
  Select,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  Textarea,
} from "@mos/ui";
import { Check, CircleCheck, Crosshair, ImageOff, Inbox, X } from "lucide-react";
import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";

import { Art } from "@/components/art";
import { BrandGlyph, BrandLogo, BrandMark } from "@/components/brand-mark";
import { ChannelLogo, ChannelTile, PlainTile } from "@/components/channel-logo";
import { STATUS_ICON } from "@/lib/calendar-icons";
import { FlowKey, FlowLater, FlowMap, FlowRoad } from "@/components/flow-map";
import { LibraryRange } from "@/components/library-range";
import { SignInLink, SignInPanel } from "@/components/sign-in";
import { FeatureDemo, StoryDemo } from "@/components/landing-demos";
import { Explainer } from "@/components/landing-explainer";
import { DayBand, DialScene, FourSteps, StoryStepHead, TeamBand, TeamOrbit } from "@/components/landing-showcase";
import { HubSection, ProblemSection, ProofSection } from "@/components/landing-story";
import { EXPLAIN } from "@/lib/site-explainers";
import { JOURNEY } from "@/lib/site-story";
import { flowRows } from "@/lib/how-it-works";
import { SITE_NAME } from "@/lib/site";
import { PraiseCard } from "@/components/praise-card";
import { previewDocument } from "@/lib/sites";

export const metadata: Metadata = { title: "Design library" };

/** Every colour token, with what it is for. Values come from the theme, so the swatches follow light and dark. */
const PREVIEW_EXAMPLE = previewDocument({ title: "Family trips to Shimla", body: "<p>Three days in the hills, with a guide who knows them.</p>" });

const COLOURS = [
  ["--mos-surface-muted", "Page"],
  ["--mos-surface-raised", "Cards"],
  ["--mos-surface", "Fields and menus"],
  ["--mos-border", "Lines"],
  ["--mos-field-edge", "Field edges"],
  ["--mos-text", "Text"],
  ["--mos-text-muted", "Quiet text"],
  ["--mos-accent", "Links"],
  ["--mos-accent-soft", "Chosen wash"],
  ["--mos-accent-fill", "Filled buttons"],
  ["--mos-success", "Good"],
  ["--mos-warning", "Careful"],
  ["--mos-danger", "Stop"],
  ["--mos-info", "Note"],
  ["--mos-wash-1", "Wallpaper blue"],
  ["--mos-wash-2", "Wallpaper emerald"],
  ["--mos-wash-3", "Wallpaper gold"],
  ["--mos-wash-4", "Wallpaper violet"],
  ["--mos-wash-5", "Wallpaper rose"],
] as const;

const TYPE = [
  ["text-[2.5rem] font-semibold tracking-tight", "Display 40"],
  ["text-3xl font-semibold tracking-tight", "Page title 30"],
  ["text-lg font-semibold", "Section 18"],
  ["text-[0.9375rem]", "Body 15"],
  ["text-sm", "Small 14"],
  ["text-[0.8125rem] text-fg-muted", "Hint 13"],
  ["text-[0.75rem] text-fg-muted", "Caption 12"],
] as const;

function Section({ id, title, intro, children }: { id: string; title: string; intro: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-20">
      <h2 id={`${id}-title`} className="text-2xl font-semibold tracking-tight">
        {title}
      </h2>
      <p className="mt-1 mb-5 max-w-2xl text-[0.9375rem] text-fg-muted">{intro}</p>
      {children}
    </section>
  );
}

function Code({ children }: { children: string }) {
  return (
    <pre className="mos-code">
      <code>{children}</code>
    </pre>
  );
}

/** The section menu: every Section on the page, in order (test/css-library.test.ts checks this). */
const SECTIONS = [
  ["font", "Font"],
  ["colours", "Colours"],
  ["glass", "Glass"],
  ["buttons", "Buttons"],
  ["fields", "Fields"],
  ["choices", "Choices"],
  ["status", "Status"],
  ["cards", "Cards and tiles"],
  ["setup", "Setup kit"],
  ["carousel", "Carousel"],
  ["logo", "Logo"],
  ["sign-in", "Sign-in"],
  ["business-mark", "Business mark"],
  ["channel-tiles", "Channel tiles"],
  ["connect-tiles", "Connect tiles"],
  ["calendar", "Calendar entries"],
  ["frame", "Frame"],
  ["preview", "Page preview"],
  ["videos", "Videos"],
  ["clips", "Clips"],
  ["course", "Course"],
  ["numbers", "Numbers"],
  ["photo-wall", "Photo wall"],
  ["tables", "Tables"],
  ["drops", "Drops and fixes"],
  ["map-grid", "Map Grid"],
  ["paper", "Newspaper"],
  ["kit", "Feature kit"],
  ["flow", "How it works"],
  ["campaigns", "Campaign tiles"],
  ["praise", "Praise"],
  ["studio", "Studio"],
  ["landing", "Landing page"],
] as const;

/**
 * The design library (owner, 2026-12-20: "Ensure that all elements are coming from a common CSS
 * library ... built on marketing.aertrip.com/css-lib"). Every shared token and class lives in
 * packages/ui/src/styles.css and every shared part in packages/ui; this page shows each one as it
 * really renders, with how to use it. test/css-lib.test.ts fails when a library class is missing here.
 */
export default function CssLibrary() {
  return (
    <div className="min-h-screen">
      <header className="mos-bar sticky top-0 z-10 border-b border-border/60">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-4 px-5">
          <Link href="/" aria-label={`${SITE_NAME} home`}>
            <BrandMark id="css-lib-mark" />
          </Link>
        </div>
      </header>
      <main className="mx-auto flex max-w-6xl flex-col gap-14 px-5 py-10">
        <PageHeader
          title="Design library"
          description={`Every colour, font, surface and part that ${SITE_NAME} is built from, in one place. The app and the website both use it, so a change here changes everywhere.`}
        />
        {/* The section menu wraps onto more lines instead of running off a phone's screen. */}
        <nav aria-label="Library sections" className="mos-segmented mos-segmented-wrap -mt-8 self-start">
          {SECTIONS.map(([id, label]) => (
            <a key={id} href={`#${id}`}>
              {label}
            </a>
          ))}
        </nav>
        <Card>
          <p className="text-[0.9375rem]">
            All styles come from <code className="font-mono text-[0.8125rem]">packages/ui/src/styles.css</code> and the
            parts in <code className="font-mono text-[0.8125rem]">@mos/ui</code>. A page imports them once:
          </p>
          <Code>{`@import "tailwindcss";\n@import "@mos/ui/styles.css";\n@source "../../../packages/ui/src";`}</Code>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            Use a token (<code className="font-mono">var(--mos-…)</code> or its Tailwind name such as{" "}
            <code className="font-mono">bg-surface-raised</code>) or a library class (<code className="font-mono">mos-…</code>
            ) instead of a raw colour, so light and dark both work and every text keeps 4.5:1.
          </p>
        </Card>

        <Section id="font" title="Font" intro="Three voices: Sora, a modern sans with a light touch of the future, for everything; Caveat handwriting to circle a word; Instrument Serif where it should feel premium.">
          <Card className="flex flex-col gap-3">
            {TYPE.map(([cls, label]) => (
              <div key={label} className="flex flex-wrap items-baseline justify-between gap-3">
                <span className={cls}>Marketing that runs itself</span>
                <code className="font-mono text-[0.75rem] text-fg-muted">{label}</code>
              </div>
            ))}
            <div className="mt-2 grid gap-3 border-t border-border/60 pt-4 sm:grid-cols-2">
              <div>
                <p className="text-lg">
                  Your posts went out <span className="mos-hand">on time</span>, every day.
                </p>
                <code className="font-mono text-[0.75rem] text-fg-muted">mos-hand · Caveat, for a word or two</code>
              </div>
              <div>
                <p className="mos-premium text-[2rem] leading-tight">
                  Marketing, <em>handled</em>.
                </p>
                <code className="font-mono text-[0.75rem] text-fg-muted">mos-premium · Instrument Serif, titles only</code>
              </div>
            </div>
            <Code>{`font-family: var(--font-sans);    /* Sora, then the device's own */\n<span className="mos-hand">on time</span>    /* var(--font-hand) */\n<h1 className="mos-premium">…</h1>          /* var(--font-premium) */`}</Code>
          </Card>
        </Section>

        <Section id="colours" title="Colours" intro="Apple's greys, emerald and gold buttons, and a soft wallpaper of five colours behind every screen.">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {COLOURS.map(([token, label]) => (
              <div key={token} className="min-w-0">
                <span
                  aria-hidden="true"
                  className="block h-14 rounded-xl border border-border/60"
                  style={{ background: `var(${token})` }}
                />
                <p className="mt-2 text-[0.8125rem] font-medium">{label}</p>
                <code className="block truncate font-mono text-[0.6875rem] text-fg-muted">{token}</code>
              </div>
            ))}
          </div>
        </Section>

        <Section id="glass" title="Glass" intro="Liquid glass: see-through, frosted, with a bright rim and a shine on top. It needs the wallpaper behind it to show. Its shadow (--mos-lift) is short on purpose: it fades out before the next card, so stacked cards never cut it.">
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-3">
            <div className="mos-liquid rounded-[22px] p-5">
              <p className="font-semibold">mos-liquid</p>
              <p className="mt-1 text-sm text-fg-muted">Cards, tiles, menus, dialogs.</p>
              <Code>{`<div className="mos-liquid rounded-[22px] p-5">`}</Code>
            </div>
            <div className="mos-glass p-5">
              <p className="font-semibold">mos-glass</p>
              <p className="mt-1 text-sm text-fg-muted">Page titles: glass with a colour wash.</p>
              <Code>{`<PageHeader title="…" />`}</Code>
            </div>
            <div className="mos-bar rounded-[22px] border border-border/60 p-5">
              <p className="font-semibold">mos-bar</p>
              <p className="mt-1 text-sm text-fg-muted">
                The top bar and the menu. Everything in it gets the same clear focus ring (Tab to see it).
              </p>
              <Button variant="ghost" size="sm" className="mt-2">
                A button in a bar
              </Button>
              <Code>{`<header className="mos-bar …">`}</Code>
              <p className="mt-3 flex items-center gap-2 text-sm text-fg-muted">
                {/* eslint-disable-next-line @next/next/no-img-element -- an example picture */}
                <img src="/icon-192.png" alt="" className="mos-account-logo" />
                mos-account-logo: the business&apos;s logo on the account button
              </p>
            </div>
          </div>
          <div className="mt-4 flex flex-wrap gap-3">
            <div className="mos-glass-stat">
              <p className="glass-stat-label">mos-glass-stat</p>
              <p className="glass-stat-value">13</p>
            </div>
            <div className="mos-glass-stat">
              <p className="glass-stat-label">glass-stat-label / value</p>
              <p className="glass-stat-value">₹0</p>
            </div>
          </div>
          <div className="mt-4 flex max-w-md flex-col gap-3" data-testid="lib-stacked-glass">
            <div className="mos-glass p-4 text-sm">Two panels, 12px apart.</div>
            <div className="mos-glass p-4 text-sm text-fg-muted">
              The shadow of the first fades out before this one starts.
            </div>
          </div>
        </Section>

        <Section id="buttons" title="Buttons" intro="Pills. The main action is emerald with a gold rim and shine; there is one per screen.">
          <Card className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <Button>Start the guided setup</Button>
              <Button variant="secondary">Secondary</Button>
              <Button variant="ghost">Ghost</Button>
              <Button variant="danger">Pause brand</Button>
              <Button variant="danger-quiet">Remove from team</Button>
              <Button variant="link">Link</Button>
            </div>
            <div className="flex max-w-xs flex-col gap-3">
              <Button variant="secondary" wrap>
                A long name a business wrote for its link page wraps inside the button instead of running off the screen
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button size="sm">Small</Button>
              <Button size="md">Medium</Button>
              <Button size="lg">Large</Button>
              <Button disabled>Disabled</Button>
            </div>
            {/* A form the browser sent before the page was ready (lib/early-press.ts). */}
            <form aria-busy="true" className="flex flex-wrap items-center gap-3">
              <Button type="button">Sending (pressed early)</Button>
            </form>
            <Code>{`<Button>Save</Button>\n<Button variant="secondary" size="sm">Cancel</Button>`}</Code>
          </Card>
        </Section>

        <Section id="fields" title="Fields" intro="Rounded, see-through fields with a label above and help below. A dropdown (mos-select) draws its own arrow, with room between it and the rounded end. A currency is picked with CurrencyPicker (mos-currency-*): the field shows the sign, code and name, and opens a side panel where you type a sign, code or name.">
          <Card className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-2">
            <Field id="lib-name" label="Company name" hint="The name your customers know you by.">
              <Input id="lib-name" placeholder="Sunrise Holidays" />
            </Field>
            <Field id="lib-kind" label="Kind of goal">
              <Select id="lib-kind" defaultValue="sales">
                <option value="sales">Sales</option>
                <option value="leads">More enquiries</option>
              </Select>
            </Field>
            <Field id="lib-file" label="A file" hint='A file field (mos-file) shows a rounded "Choose file" button a finger can tap.'>
              <Input id="lib-file" type="file" />
            </Field>
            <Field id="lib-currency" label="Currency (CurrencyPicker)" hint="mos-currency-field, mos-currency-sign, mos-currency-code, mos-currency-name, mos-currency-chevron; the panel: mos-currency-panel, mos-currency-search, mos-currency-list, mos-currency-option, mos-currency-text, mos-currency-none.">
              <CurrencyPicker id="lib-currency" name="lib_currency" defaultValue="INR" describedBy="lib-currency-hint" />
            </Field>
            <Field id="lib-currency-empty" label="Currency that may be left empty" hint="emptyLabel adds the empty choice at the top of the list.">
              <CurrencyPicker id="lib-currency-empty" name="lib_currency_empty" emptyLabel="Not money" describedBy="lib-currency-empty-hint" />
            </Field>
            <Field id="lib-when" label="Date and time that may be left empty (mos-date)" hint="Input with a date or time type. While it is empty its text is hidden (data-empty), as Safari would show today at 12:30 PM.">
              <Input id="lib-when" type="datetime-local" />
            </Field>
            <Field id="lib-date" label="Date that may be left empty (DateInput)" hint="Leave empty for no limit. mos-date with data-empty: Safari's painted-in date is hidden until focus, and a muted dd/mm/yyyy (hh:mm for a time) shows instead.">
              <DateInput id="lib-date" name="lib_date" />
            </Field>
            <div className="grid grid-cols-[7.5rem_minmax(0,1fr)] gap-3">
              <Field id="lib-currency-narrow" label="Narrow" hint="Under 12rem the name steps out.">
                <CurrencyPicker id="lib-currency-narrow" name="lib_currency_narrow" defaultValue="INR" describedBy="lib-currency-narrow-hint" />
              </Field>
              <Field id="lib-price" label="Price">
                <Input id="lib-price" inputMode="decimal" placeholder="1299" />
              </Field>
            </div>
            <Field id="lib-notes" label="Notes" error="Write a sentence or two">
              <Textarea id="lib-notes" aria-invalid="true" />
            </Field>
            <div className="flex flex-col gap-2 text-sm">
              <label className="flex items-center gap-2">
                <input type="checkbox" defaultChecked /> Tick box
              </label>
              <label className="flex items-center gap-2">
                <input type="radio" name="lib-radio" defaultChecked /> Choice
              </label>
            </div>
            <div className="flex flex-col gap-2">
              <p className="text-[0.8125rem] font-medium">
                mos-option: the highlighted row of a menu, the search palette or the currency list (data-highlighted or data-active)
              </p>
              <ul className="mos-liquid flex flex-col gap-0.5 rounded-2xl p-1.5 text-sm">
                <li className="mos-option rounded-lg px-2.5 py-1.5">Preferences</li>
                <li className="mos-option rounded-lg px-2.5 py-1.5" data-active="">
                  Your account (highlighted)
                </li>
                <li className="mos-option rounded-lg px-2.5 py-1.5">Sign out</li>
              </ul>
            </div>
            <Code>{`<Field id="name" label="Company name" hint="…">\n  <Input id="name" name="name" />\n</Field>`}</Code>
          </Card>
        </Section>

        <Section id="choices" title="Choices" intro="Picture tiles, pill switchers and tabs. Real radio buttons and links underneath, so forms work without JavaScript.">
          <div className="flex flex-col gap-4">
            <FieldGroup title="FieldGroup" description="A glass panel for one part of a form." icon={<Art name="target" size={48} />}>
              <OptionTiles
                name="lib-cadence"
                legend="OptionTiles"
                defaultValue="weekly"
                options={[
                  { value: "daily", label: "Every day", hint: "A short check each morning", icon: <Art name="alarm-clock" size={40} /> },
                  { value: "weekly", label: "Every week", hint: "A summary on Monday", icon: <Art name="calendar" size={40} /> },
                  { value: "monthly", label: "Every month", hint: "The month in review", icon: <Art name="chart-column" size={40} /> },
                ]}
              />
              <Segmented
                name="lib-theme"
                legend="Segmented"
                defaultValue="auto"
                options={[
                  { value: "auto", label: "System" },
                  { value: "light", label: "Light" },
                  { value: "dark", label: "Dark" },
                ]}
              />
              <Segmented
                name="lib-billing"
                legend="Segmented with a hint"
                defaultValue="monthly"
                options={[
                  { value: "monthly", label: "Monthly" },
                  { value: "yearly", label: "Yearly", hint: "Pay for 10 months, get 12" },
                ]}
              />
              <Segmented
                name="lib-many"
                legend="Segmented with many options: one line that scrolls sideways (mos-scroll-x), never two rows"
                defaultValue="weekly"
                options={[
                  { value: "daily", label: "Every day" },
                  { value: "weekly", label: "Every week" },
                  { value: "before", label: "Before each event" },
                  { value: "reveal", label: "A reveal, then explainers" },
                  { value: "monthly", label: "Once a month" },
                ]}
              />
            </FieldGroup>
            <Card className="flex flex-col gap-5">
              <p className="text-sm text-fg-muted">Inside a card a FieldGroup is drawn flat: no box in a box, only a thin line above it.</p>
              <FieldGroup title="FieldGroup in a card" description="The card's parts still read as parts." icon={<Art name="target" size={48} />}>
                <Segmented
                  name="lib-when"
                  legend="Segmented with long labels: the pills stay whole and the track (mos-scroll-x) scrolls"
                  defaultValue="week"
                  options={[
                    { value: "week", label: "Days of the week" },
                    { value: "day", label: "Every day" },
                    { value: "few", label: "Every few days" },
                    { value: "dates", label: "Chosen dates" },
                    { value: "events", label: "Before events" },
                  ]}
                />
              </FieldGroup>
            </Card>
            <Card className="flex flex-col gap-4">
              <div>
                <p className="mb-2 text-[0.8125rem] font-medium">mos-segmented (links, chosen one has aria-current=&quot;page&quot;)</p>
                <nav aria-label="Example status" className="mos-segmented">
                  <a href="#choices" aria-current="page">
                    Waiting
                  </a>
                  <a href="#choices">Approved</a>
                  <a href="#choices">Rejected</a>
                </nav>
              </div>
              <div>
                <p className="mb-2 text-[0.8125rem] font-medium">
                  Strong chosen state (buttons with aria-pressed, tabs with aria-selected, inside mos-segmented)
                </p>
                <div role="group" aria-label="Example budget period" className="mos-segmented">
                  <button type="button" aria-pressed="false">
                    Daily
                  </button>
                  <button type="button" aria-pressed="true">
                    Monthly
                  </button>
                  <button type="button" aria-pressed="false">
                    Yearly
                  </button>
                </div>
              </div>
              <div>
                <p className="mb-2 text-[0.8125rem] font-medium">mos-segmented-even (fills the width) · mos-segmented-wrap (many options wrap, left to right). A plain mos-segmented stays one line and scrolls sideways on a phone, its cut-off edge fading out</p>
                <div role="group" aria-label="Example even switcher" className="mos-segmented mos-segmented-even max-w-sm">
                  <button type="button" aria-pressed="false">
                    Ask me
                  </button>
                  <button type="button" aria-pressed="true">
                    Do it
                  </button>
                  <button type="button" aria-pressed="false">
                    Off
                  </button>
                </div>
              </div>
              <div>
                <label htmlFor="lib-range" className="mb-2 block text-[0.8125rem] font-medium">
                  mos-range (a liquid glass slider: clear glass knob, green fill to the knob; set --at from 0 to 1)
                </label>
                <LibraryRange id="lib-range" />
              </div>
              <Tabs defaultValue="one">
                <TabsList>
                  <TabsTrigger value="one">Tabs</TabsTrigger>
                  <TabsTrigger value="two">On a mos-track</TabsTrigger>
                </TabsList>
                <TabsContent value="one" className="text-sm text-fg-muted">
                  Tabs switch panels on the same page.
                </TabsContent>
                <TabsContent value="two" className="text-sm text-fg-muted">
                  The track is the same glass as the pill switcher.
                </TabsContent>
              </Tabs>
              <Disclosure label="Disclosure: more options" openLabel="Fewer options">
                <p className="text-sm text-fg-muted">
                  The rest waits behind one click. A chosen tab, an open panel and a picked option stay in the address after #,
                  so a Refresh shows the page as it was left.
                </p>
              </Disclosure>
              <div>
                <p className="mb-2 text-[0.8125rem] font-medium">
                  Chosen everywhere: the same emerald pill on Tabs, Segmented and mos-pick (a radio button with aria-checked); a chosen
                  row in a list is mos-chosen-row; a chip link with aria-current=&quot;page&quot; is chosen too.
                </p>
                <div role="radiogroup" aria-label="Example pick" className="mb-3 inline-flex gap-1 rounded-lg border border-border bg-surface-muted p-1">
                  <button type="button" role="radio" aria-checked="true" className="mos-pick rounded-md px-3 py-1.5 text-sm font-medium">
                    Light
                  </button>
                  <button type="button" role="radio" aria-checked="false" className="mos-pick rounded-md px-3 py-1.5 text-sm text-fg-muted">
                    Dark
                  </button>
                </div>
                <ul className="flex max-w-xs flex-col gap-1 text-sm">
                  <li className="mos-chosen-row rounded-xl px-3 py-2 font-medium">The chosen row</li>
                  <li className="rounded-xl px-3 py-2 text-fg-muted">Another row</li>
                </ul>
                <nav aria-label="Example chip links" className="mos-chips mt-3">
                  <span className="mos-chip" aria-current="page">
                    All
                  </span>
                  <span className="mos-chip">Photos</span>
                </nav>
              </div>
              <Code>{`<nav className="mos-segmented">\n  <Link href="?s=a" aria-current="page">A</Link>\n  <Link href="?s=b">B</Link>\n</nav>\n<button aria-pressed="true">Monthly</button>   /* inside mos-segmented */\n<input type="range" className="mos-range" style={{ "--at": 0.4 }} />`}</Code>
            </Card>
          </div>
        </Section>

        <Section id="status" title="Status" intro="Chips and notes always say it in words, never by colour alone.">
          <Card className="flex flex-col gap-4">
            <div className="flex flex-wrap gap-2">
              <Badge>Draft</Badge>
              <Badge tone="info">Planned</Badge>
              <Badge tone="accent">In progress</Badge>
              <Badge tone="warning">Waiting for you</Badge>
              <Badge tone="success">Live</Badge>
              <Badge tone="danger">Failed</Badge>
            </div>
            <div className="flex max-w-xs flex-wrap gap-2" data-testid="lib-badge-wrap">
              <Badge tone="info" wrap>
                Someone&apos;s own words, such as a long idea or https://example.com/a-very-long-link-that-would-run-out-of-its-card, wrap instead
              </Badge>
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1" data-testid="css-lib-compact-alert">
              <Button variant="secondary">Check now</Button>
              <InlineAlert compact tone="success" title="2 changes found." />
              <span className="text-[0.8125rem] text-fg-muted">InlineAlert compact: one line beside a button, no box.</span>
            </div>
            <Code>{`<Badge tone="success">Live</Badge>\n<InlineAlert tone="warning" title="…" />`}</Code>
          </Card>
          {/* On the page background, so each alert is its own box (inside a card it turns into a line). */}
          <div className="mt-4 grid grid-cols-[minmax(0,1fr)] gap-3 md:grid-cols-2">
            <InlineAlert tone="info" title="A note" />
            <InlineAlert tone="success" title="Saved" />
            <InlineAlert tone="warning" title="Needs a look" />
            <InlineAlert tone="danger" title="Something went wrong" />
          </div>
          <Card className="mt-4 flex flex-col gap-3">
            <p className="font-semibold">mos-timeline</p>
            <ol className="mos-timeline text-sm">
              <li data-tone="success">
                <span className="font-medium">Placed an order · ₹4,500.00</span>
                <span className="block text-[0.8125rem] text-fg-muted">12 Dec, 7:10 pm</span>
              </li>
              <li data-tone="info">
                <span className="font-medium">Email delivered</span>
                <span className="block text-[0.8125rem] text-fg-muted">Monsoon newsletter · 10 Dec, 9:00 am</span>
              </li>
              <li>
                <span className="font-medium">Became a contact</span>
                <span className="block text-[0.8125rem] text-fg-muted">Imported from a file · 1 Dec</span>
              </li>
            </ol>
            <Code>{`<ol className="mos-timeline">\n  <li data-tone="success">…</li>\n</ol>`}</Code>
          </Card>
        </Section>

        <Section id="cards" title="Cards and tiles" intro="Glass cards hold a topic; tiles are big tappable cards with a 3D picture.">
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-3">
            <Card>
              <p className="font-semibold">Card</p>
              <p className="mt-1 text-sm text-fg-muted">mos-liquid, 22 px corners.</p>
            </Card>
            <a href="#cards" className="tile tile-link tile-lead">
              <span className="flex items-start justify-between gap-3">
                <span className="tile-art">
                  <Art name="bot" size={48} />
                </span>
                <span className="tile-status">
                  <span aria-hidden="true" className="tile-dot tile-dot-on" />
                  Active
                </span>
              </span>
              <span className="tile-title">tile tile-link tile-lead</span>
              <span className="mt-1 text-sm text-fg-muted">Lifts on hover, gold glow.</span>
            </a>
            <div className="tile tile-quiet">
              <span className="tile-art tile-art-quiet">
                <Art name="sparkles" size={32} />
              </span>
              <span className="tile-title">tile tile-quiet</span>
              <span className="mt-1 text-sm text-fg-muted">Not set up yet.</span>
            </div>
          </div>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <EmptyState title="EmptyState" icon={Inbox}>
              Says what will appear here and how to start.
            </EmptyState>
            <div className="mos-liquid welcome-card flex items-center gap-3 p-5">
              <span aria-hidden="true" className="welcome-initial">
                S
              </span>
              <span>
                <span className="block font-medium">welcome-card, welcome-initial</span>
                <span className="block text-[0.75rem] text-fg-muted">The welcome screen&apos;s card and a business&apos;s initial</span>
              </span>
            </div>
          </div>
          <Card className="mt-4 flex flex-col gap-4" data-testid="css-lib-nested">
            <p className="font-semibold">An EmptyState inside a Card</p>
            <EmptyState title="Drawn flat: no box inside a box" icon={Inbox}>
              Glass inside glass (an empty state, a card or a mos-liquid panel) loses its fill, rim, shadow and shine.
            </EmptyState>
            <p className="font-semibold">An InlineAlert inside a Card</p>
            <InlineAlert tone="warning" title="Drawn as a line, not a box">
              An alert inside a card keeps its colour and icon, with a line on its start side instead of a rim and fill.
            </InlineAlert>
          </Card>
        </Section>

        <Section
          id="setup"
          title="Setup kit"
          intro="Playful parts for guided steps: one question per card, big 3D picture tiles that glow when chosen, chips, a slider, a progress rail, a hand-written hint and the orbit that spins while your AI team reads a website."
        >
          <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[15rem_minmax(0,1fr)]">
            <StepRail
              title="Example steps"
              note="About 3 minutes"
              steps={[
                { key: "a", label: "Start here", href: "#setup", state: "done" },
                { key: "b", label: "Your business", href: "#setup", state: "todo", current: true, art: <Art name="building" size={20} small /> },
                { key: "c", label: "Your goals", href: "#setup", state: "todo", art: <Art name="target" size={20} small /> },
              ]}
            />
            <div className="flex flex-col gap-6">
              <QuestionCard
                title="Who buys from you?"
                hint="QuestionCard (mos-question, mos-question-art), stacked, with an AiBadge (mos-ai-badge)."
                art={<Art name="users" size={72} />}
                badge={<AiBadge />}
                stacked
                headingLevel={3}
              >
                <PictureChoice
                  name="lib_models"
                  legend="PictureChoice: mos-picture-grid, mos-picture, mos-picture-art, mos-picture-tick"
                  multiple
                  defaultValue={["b2c"]}
                  options={[
                    { value: "b2c", label: "People", hint: "Consumers", icon: <Art name="users" size={64} /> },
                    { value: "b2b", label: "Businesses", hint: "Companies", glow: "blue", icon: <Art name="building" size={64} /> },
                    { value: "d2c", label: "My own brand", hint: "Direct", glow: "gold", icon: <Art name="shopping-bag" size={64} /> },
                    { value: "services", label: "Services", hint: "Expertise", glow: "rose", icon: <Art name="handshake" size={64} /> },
                  ]}
                />
                <PictureChoice
                  name="lib_goals"
                  legend="PictureChoice round (data-round)"
                  multiple
                  round
                  defaultValue={["sales"]}
                  options={[
                    { value: "sales", label: "More sales", icon: <Art name="shopping-bag" size={64} /> },
                    { value: "known", label: "Get better known", icon: <Art name="megaphone" size={64} /> },
                    { value: "search", label: "Show up in search", icon: <Art name="search" size={64} /> },
                  ]}
                />
              </QuestionCard>
              <QuestionCard title="Chips, slider and hint" hint="mos-chips, mos-chip, mos-chip-emoji, mos-chip-box, mos-chip-remove; mos-picture-missing (SitePicture); mos-photo-whole; mos-site-logo (SiteLogo); mos-stops, mos-stops-value; mos-hint." headingLevel={3}>
                <div className="flex flex-wrap gap-2">
                  <label className="mos-chip">
                    <input type="checkbox" name="lib_yes_off" />
                    <span aria-hidden="true" className="mos-chip-box" />
                    A yes/no chip, not ticked
                  </label>
                  <label className="mos-chip">
                    <input type="checkbox" name="lib_yes_on" defaultChecked />
                    <span aria-hidden="true" className="mos-chip-box" />
                    A yes/no chip, ticked
                  </label>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <SitePicture src="/icon-192.png" alt="A picture from the business's website" className="h-8 max-w-24 object-contain" />
                  <span className="mos-picture-missing" role="img" aria-label="A picture that could not be shown">
                    <ImageOff aria-hidden="true" className="size-4" />
                    <span>Can&apos;t show this one</span>
                  </span>
                  <span className="text-[0.8125rem] text-fg-muted">SitePicture, and mos-picture-missing when it cannot load</span>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <span className="block w-28">
                    <SitePicture src="/landing/tour-poster.webp" alt="A wide photo, shown whole" className="mos-photo-whole" />
                  </span>
                  <span className="text-[0.8125rem] text-fg-muted">mos-photo-whole: a photo to choose from, never cropped</span>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <SiteLogo sources={["/icon-192.png"]} fallback={<Art name="binoculars" size={40} />} />
                  <SiteLogo sources={[]} fallback={<Art name="binoculars" size={40} />} />
                  <span className="text-[0.8125rem] text-fg-muted">SiteLogo (mos-site-logo): a company&apos;s logo from its own site, its stand-in picture when it has none</span>
                </div>
                <ChipChoice
                  name="lib_countries"
                  legend="ChipChoice"
                  defaultValue={["IN"]}
                  options={[
                    { value: "IN", label: "India", emoji: "🇮🇳" },
                    { value: "AE", label: "United Arab Emirates", emoji: "🇦🇪" },
                    { value: "SG", label: "Singapore", emoji: "🇸🇬" },
                  ]}
                />
                <ChipInput name="lib_channels" legend="ChipInput (free text, posts one value per chip)" defaultValues={["Website"]} suggestions={["WhatsApp", "Instagram"]} />
                <RangeChoice
                  name="lib_spend"
                  label="RangeChoice"
                  defaultIndex={2}
                  stops={[
                    { value: "", label: "Not sure yet" },
                    { value: "a", label: "Under ₹25K" },
                    { value: "b", label: "₹25K–₹1L" },
                    { value: "c", label: "₹1L+" },
                  ]}
                />
                <label className="mos-hero-input flex items-center gap-3">
                  <span className="sr-only">Example big field</span>
                  <input placeholder="mos-hero-input: yourwebsite.com" />
                </label>
                <StepBar flat start={<span className="text-sm text-fg-muted">StepBar flat (mos-step-bar[data-flat]): a short step&apos;s bar, flat in its card</span>}>
                  <Button type="button">Continue</Button>
                </StepBar>
              </QuestionCard>
              <StepBar start={<span className="text-sm text-fg-muted">StepBar (mos-step-bar mos-bar): floats under a long step, outside its cards</span>}>
                <HintBubble>Just fix what&apos;s off.</HintBubble>
                <Button type="button">Continue</Button>
              </StepBar>
              <div>
                <div className="mos-ticked-bar">
                  <p className="mos-ticked-count">3 contacts ticked</p>
                  <p className="text-sm text-fg-muted">
                    Ticked bar (mos-ticked-bar, mos-ticked-count; TickedBar in apps/web): the actions for the rows ticked in a long
                    list, flat at the end of the list&apos;s card (a hairline above, no box of its own). Once a row is ticked and this is out of view, the one-line mos-ticked-float
                    below floats at the bottom of the screen with the count and a button that goes here.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <Button type="button" variant="secondary">
                      Apply
                    </Button>
                  </div>
                </div>
                {/* Shown in place here; in a page it is fixed to the bottom of the screen. */}
                <div className="mos-ticked-float relative! left-0! bottom-0! mt-3 transform-none!">
                  <span className="mos-ticked-count">3 contacts ticked</span>
                  <Button type="button" size="sm">
                    Tag them
                  </Button>
                </div>
                {/* Shown in place here; in a page it floats at the bottom right of the screen. */}
                <p className="mt-4 text-sm text-fg-muted">
                  Chief MO (mos-chief-fab, mos-chief-mark, mos-chief-name, mos-chief-hint; AssistantDrawer in apps/web): the assistant&apos;s
                  floating button on every brand page: Chief MO&apos;s 3D face (public/art/icons/chief-mo.webp) alone, its name in the tooltip; it rises above mos-ticked-float.
                </p>
                <button type="button" className="mos-chief-fab relative! right-auto! bottom-auto! mt-2" title="Chief MO, your CMO · Ctrl J">
                  {/* eslint-disable-next-line @next/next/no-img-element -- a static picture */}
                  <img className="mos-chief-mark" src="/art/icons/chief-mo.webp" alt="" aria-hidden="true" />
                  <span>
                    <span className="mos-chief-name">Chief MO</span>
                    <span className="mos-chief-hint">your CMO · Ctrl J</span>
                  </span>
                </button>
                <p className="mt-6 text-sm text-fg-muted">
                  Chief MO&apos;s pointer (mos-pointer-ring, mos-pointer-note; ScreenPointer in apps/web): rings the element a reply points
                  at, with a note under it. In a page both are fixed over the element.
                </p>
                <div className="mos-pointer-demo relative mt-3 mb-14 inline-block">
                  <Button type="button" variant="secondary">
                    New budget
                  </Button>
                  <span className="mos-pointer-ring -inset-1.5" aria-hidden="true" />
                  <span className="mos-pointer-note top-full left-0 mt-3 whitespace-nowrap">
                    <Crosshair aria-hidden="true" />
                    <span>Here: New budget</span>
                    <button type="button" aria-label="Stop pointing">
                      <X aria-hidden="true" />
                    </button>
                  </span>
                </div>
              </div>
              <Card className="grid grid-cols-[minmax(0,1fr)] items-center gap-8 md:grid-cols-[1fr_auto]">
                <div>
                  <p className="mb-3 text-sm font-semibold">ScanChecklist (mos-scan-list, mos-scan-mark) and Orbit (mos-orbit-clip keeps its turning ring inside the page)</p>
                  <p className="mb-4 text-[0.8125rem] text-fg-muted">
                    Orbit: mos-orbit, mos-orbit-centre, mos-orbit-ring, mos-orbit-item; busy spins faster. Progress rail: mos-rail,
                    mos-rail-step, mos-rail-dot, mos-rail-meter.
                  </p>
                  <ScanChecklist
                    label="Example scan"
                    items={[
                      { label: "Found your website", state: "done" },
                      { label: "Read 12 of 30 pages", state: "working" },
                      { label: "Filling in your answers", state: "waiting" },
                    ]}
                  />
                </div>
                {/* The orbit's items stand half outside its ring: keep room for them inside the card. */}
                <div className="md:px-8">
                  <Orbit
                    busy
                    centre={<Art name="globe" size={128} />}
                    items={(["palette", "images", "package", "users", "target", "star"] as const).map((n) => (
                      <Art key={n} name={n} size={52} />
                    ))}
                  />
                </div>
              </Card>
              <Card>
                <p className="mb-1 text-sm font-semibold">List row with actions (mos-list-row, mos-list-row-main, mos-list-row-actions)</p>
                <p className="text-[0.8125rem] text-fg-muted">The buttons go onto their own line when the row has no room, so the words keep their width.</p>
                <ul className="flex flex-col divide-y divide-border">
                  <li className="mos-list-row">
                    <Art name="binoculars" size={40} />
                    <div className="mos-list-row-main">
                      <p className="truncate font-semibold">Chai Point Beverages International</p>
                      <p className="truncate text-[0.8125rem] text-fg-muted">chaipoint.example · Instagram @chaipoint</p>
                    </div>
                    <div className="mos-list-row-actions">
                      <a className="text-sm font-medium text-accent hover:underline" href="#setup">
                        Change
                      </a>
                      <Button type="button" variant="secondary">
                        Remove
                      </Button>
                    </div>
                  </li>
                </ul>
              </Card>
            </div>
          </div>
          <Code>{`<QuestionCard title="…" art={<Art …/>} badge={<AiBadge />} stacked>\n  <PictureChoice name="…" legend="…" multiple options={[…]} />\n</QuestionCard>`}</Code>
        </Section>

        <Section id="carousel" title="Carousel" intro="A row of cards that moves left and right: swipe, scroll or use the two glass buttons. The middle card is full size.">
          <div className="mos-carousel-band">
            <Carousel className="mos-carousel-on-dark" label="Example carousel" previousLabel="Previous card" nextLabel="Next card">
              {["strategist", "copywriter", "data"].map((hero) => (
                <li key={hero} className="mos-carousel-slide">
                  <div className="mos-hero-card">
                    <Image src={`/art/heroes/${hero}.webp`} alt="" width={560} height={560} unoptimized className="mos-hero-card-art" />
                    <p className="mos-hero-card-name">mos-hero-card</p>
                    <p className="mos-hero-card-job">mos-hero-card-art, mos-hero-card-name, mos-hero-card-job</p>
                  </div>
                </li>
              ))}
            </Carousel>
          </div>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            Carousel: mos-carousel, mos-carousel-track, mos-carousel-slide, mos-carousel-nav, mos-carousel-btn; on a dark band add mos-carousel-on-dark; mos-carousel-band is the dark band itself where a page has none
          </p>
        </Section>

        <Section id="logo" title="Logo" intro="The AUTOGROWX wordmark and its X icon. Forest green with a gold arrow on light pages; the green turns lighter on dark pages so the letters stay readable. Use the parts, never a picture of the logo.">
          <div className="flex flex-wrap items-center gap-8">
            <BrandLogo id="css-lib-logo" className="mos-logo h-8" />
            <BrandGlyph id="css-lib-glyph" size={56} />
          </div>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            mos-logo (the wordmark, in --mos-logo-ink) · mos-logo-arrow (the arrow, in --mos-logo-gold) · mos-glyph-tile, mos-glyph-x, mos-glyph-arrow (the icon, in --mos-glyph-tile, --mos-glyph-x, --mos-glyph-gold). Parts: BrandLogo, BrandGlyph, BrandMark from components/brand-mark.tsx
          </p>
          <Code>{`<BrandLogo id="top-logo" />\n<BrandGlyph id="menu-icon" size={28} />`}</Code>
        </Section>

        <Section id="sign-in" title="Sign-in" intro="The sign-in pop-up: the AUTOGROWX wordmark as its heading, Continue with Google, Apple or Microsoft (those switched on) and with email, an or-rule, and company sign-in (SSO) by work email. The same panel is the /sign-in page.">
          <div className="flex flex-wrap items-start gap-6">
            <div className="mos-liquid welcome-card w-full max-w-[25rem]">
              <SignInPanel id="css-lib-signin" returnTo="/css-lib" providers={["google", "apple", "microsoft"]} titleAs="h3" />
            </div>
            <div className="flex flex-col gap-3">
              <SignInLink className={buttonVariants({ variant: "secondary" })} returnTo="/css-lib" providers={["google", "apple", "microsoft"]}>
                Open the pop-up
              </SignInLink>
              <Dialog>
                <DialogTrigger asChild>
                  <Button variant="secondary">Open a form dialog</Button>
                </DialogTrigger>
                <DialogContent>
                  <div className="mos-dialog-body">
                    <DialogTitle className="text-lg font-semibold">Connect Telegram</DialogTitle>
                    <DialogDescription className="text-[0.8125rem] text-fg-muted">
                      A dialog that holds a form pads its inside with mos-dialog-body.
                    </DialogDescription>
                    <Field id="css-lib-dialog-token" label="Bot token">
                      <Input id="css-lib-dialog-token" />
                    </Field>
                    <Button>Connect Telegram</Button>
                  </div>
                </DialogContent>
              </Dialog>
            </div>
          </div>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            mos-dialog (a centred glass pop-up) · mos-dialog-backdrop (the dimmed page behind) · mos-dialog-close (its round close button) · mos-dialog-scroll (the inside that scrolls, so the close button stays put) · mos-dialog-body (the padded inside of a dialog that holds a form, its first row clear of the close button) · mos-signin (the panel) · mos-signin-head · mos-signin-title and mos-signin-logo (the wordmark as the heading) · mos-signin-or (the or-rule) · mos-signin-note (the small print) · mos-signin-who (who is signing in, with Change) · mos-signin-code (a six-digit code field) · mos-signin-qr (the authenticator QR code on white) · mos-signin-secret (its setup key). Parts: Dialog, DialogContent from @mos/ui; SignInPanel, SignInLink from components/sign-in.tsx; OwnSignIn from components/own-sign-in.tsx
          </p>
          <Code>{`<SignInLink className="…">Sign in</SignInLink>\n<Dialog open={open} onOpenChange={setOpen}>\n  <DialogContent>…</DialogContent>\n</Dialog>\n<DialogContent><div className="mos-dialog-body">…form…</div></DialogContent>`}</Code>
        </Section>

        <Section
          id="business-mark"
          title="Business mark"
          intro="Each business in the account menu's switcher, and each brand on the Team page's brand choices (large size): its logo on a white tile when it has one, otherwise its first letter on one of eight colours that comes from its id."
        >
          <div className="flex flex-wrap items-center gap-3">
            {["0", "1", "2", "3", "4", "5", "6", "7"].map((hue) => (
              <span key={hue} className="mos-business-mark" data-hue={hue} aria-hidden="true">
                {"ABCDEFGH"[Number(hue)]}
              </span>
            ))}
            <span className="mos-business-mark mos-business-mark-logo" aria-hidden="true">
              {/* eslint-disable-next-line @next/next/no-img-element -- the library's own example */}
              <img src="/icon.svg" alt="" />
            </span>
            <span className="mos-business-mark mos-business-mark-md" data-hue="2" aria-hidden="true">
              S
            </span>
            <span className="mos-business-mark mos-business-mark-lg" data-hue="1" aria-hidden="true">
              S
            </span>
            <span className="mos-business-mark mos-business-mark-logo mos-business-mark-lg" aria-hidden="true">
              {/* eslint-disable-next-line @next/next/no-img-element -- the library's own example */}
              <img src="/icon.svg" alt="" />
            </span>
          </div>
          <p className="mt-3 font-mono text-[0.75rem] text-fg-muted">
            mos-business-mark data-hue=&quot;0&quot;…&quot;7&quot; · mos-business-mark mos-business-mark-logo (with an img inside) · add
            mos-business-mark-md for the business list and sidebar, mos-business-mark-lg for a choice tile
          </p>
        </Section>
        <Section id="channel-tiles" title="Channel tiles" intro="Each channel's own logo in white on a rounded square of its brand colour, like an app icon. Google keeps its four colours on white; black and white tiles get a hairline edge.">
          <div className="flex flex-wrap items-center gap-4">
            {["instagram", "facebook", "whatsapp", "youtube", "linkedin", "google", "x", "snapchat", "telegram"].map((c) => (
              <ChannelLogo key={c} channel={c} size={48} tile title={c} />
            ))}
            <PlainTile kind="web" size={48} />
            <PlainTile kind="mail" size={48} />
            <PlainTile kind="ads" size={48} />
            <PlainTile kind="more" size={48} />
          </div>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            mos-brand-tile (sets its colour from --mos-tile) · mos-brand-tile-edge · mos-brand-tile-web, mos-brand-tile-mail, mos-brand-tile-ads, mos-brand-tile-more. Parts: ChannelLogo with tile, PlainTile from components/channel-logo.tsx
          </p>
          <Code>{`<ChannelLogo channel="instagram" size={48} tile />\n<PlainTile kind="web" size={48} />\n<ChannelTile channel={entry.channel} size={20} /> // either one, picked by channel`}</Code>
        </Section>

        <Section id="connect-tiles" title="Connect tiles" intro="One tile per platform on Connected accounts and in setup: its logo, what it brings, and one Connect button lined up at the bottom. data-state is ready (one press connects), on (already connected, green) or soon (not open yet, logo greyed, words at full contrast).">
          <ul className="mos-connect-grid" aria-label="Connect tiles example">
            <li className="mos-connect-tile" data-state="ready">
              <div className="mos-connect-head">
                <ChannelLogo channel="instagram" size={40} tile />
                <p className="mos-connect-name">Instagram</p>
              </div>
              <p className="mos-connect-what">Your account&apos;s reach, read every few hours.</p>
              <div className="mos-connect-foot">
                <Button>Connect</Button>
                <p className="mos-connect-how">Sign in with Facebook, then pick your account.</p>
              </div>
            </li>
            <li className="mos-connect-tile" data-state="on">
              <div className="mos-connect-head">
                <ChannelLogo channel="google_analytics" size={40} tile />
                <div>
                  <p className="mos-connect-name">Google Analytics 4</p>
                  <span className="mos-connect-done">
                    <CircleCheck aria-hidden="true" />
                    Connected
                  </span>
                </div>
              </div>
              <p className="mos-connect-what">Visits, sign-ups and sales on your website.</p>
              <div className="mos-connect-foot">
                <Button variant="secondary">Connect another</Button>
              </div>
            </li>
            <li className="mos-connect-tile" data-state="soon">
              <div className="mos-connect-head">
                <ChannelLogo channel="facebook" size={40} tile />
                <div>
                  <p className="mos-connect-name">Facebook Pages</p>
                  <Badge>Coming soon</Badge>
                </div>
              </div>
              <p className="mos-connect-what">Your Page&apos;s reach and post numbers.</p>
              <div className="mos-connect-foot">
                <p className="mos-connect-how">Not open yet: {SITE_NAME} is finishing its link with Facebook.</p>
              </div>
            </li>
          </ul>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            mos-connect-grid · mos-connect-tile data-state=&quot;ready|on|soon&quot; · mos-connect-head · mos-connect-name · mos-connect-what · mos-connect-foot · mos-connect-how · mos-connect-done. Part: ConnectTiles from components/connect-tiles.tsx
          </p>
          <Code>{`<ConnectTiles org={org} brand={brand} connectors={connectors} connected={countsByPlatform} />`}</Code>
        </Section>

        <Section id="calendar" title="Calendar entries" intro="The calendar's parts: an entry as a chip tinted in its channel's colour with its tile, as a week card, and the filter pills with a picture and a count. The month and week grids are one mos-liquid panel (cal-month) with flat days inside; today is an emerald disc with a gold rim.">
          <div className="flex max-w-xl flex-col gap-3">
            <div className="flex flex-wrap gap-1.5">
              {(["idea", "planned", "in_production", "ready"] as const).map((st, i) => {
                const Icon = STATUS_ICON[st];
                return (
                  <button key={st} type="button" className="cal-key" aria-pressed={i < 3}>
                    <span className="cal-key-icon" data-status={st}>
                      <Icon aria-hidden="true" />
                    </span>
                    {["Idea", "Planned", "In production", "Ready"][i]}
                    <span className="cal-key-count">{i + 2}</span>
                  </button>
                );
              })}
              <span className="cal-key" data-channel="instagram">
                <ChannelTile channel="instagram" size={18} className="cal-tile" />
                Instagram
                <span className="cal-key-count">5</span>
              </span>
            </div>
            <div className="grid max-w-xs gap-1">
              {[
                ["instagram", "planned", "10:00", "Monsoon getaway deals"],
                ["youtube", "ready", "17:00", "Packing tips video"],
                ["x", "idea", "13:00", "Travel quiz"],
                ["email", "cancelled", "08:00", "Festive offers"],
              ].map(([ch, st, time, topic]) => (
                <span key={topic} className="cal-chip" data-layout="cell" data-channel={ch} data-status={st}>
                  <ChannelTile channel={ch!} size={16} className="cal-tile" />
                  <span className="cal-chip-time">{time}</span>
                  <span className="cal-chip-topic">{topic}</span>
                </span>
              ))}
              <span className="cal-chip max-w-36" data-layout="cell" data-channel="instagram" data-status="planned">
                <ChannelTile channel="instagram" size={16} className="cal-tile" />
                <span className="cal-chip-time">10:00</span>
                <span className="cal-chip-topic">Christmas offer reel</span>
                <span className="cal-chip-tag" data-tone="warning">
                  <span className="cal-chip-tag-text">To post by hand</span>
                </span>
              </span>
            </div>
            <span className="cal-chip max-w-44" data-layout="card" data-channel="whatsapp" data-status="planned">
              <ChannelTile channel="whatsapp" size={22} className="cal-tile" />
              <span className="cal-chip-body">
                <span className="cal-chip-line">
                  <span className="cal-chip-time">14:00</span>
                  <span className="cal-chip-tag" data-tone="info">
                    <STATUS_ICON.planned aria-hidden="true" className="cal-chip-tag-icon" />
                    <span className="cal-chip-tag-text">Planned</span>
                  </span>
                </span>
                <span className="cal-chip-topic">Deal of the day</span>
                <span className="cal-chip-where">WhatsApp broadcast</span>
              </span>
            </span>
          </div>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            cal-chip (data-layout cell, row or card; data-channel; data-status) · cal-chip-time, cal-chip-topic, cal-chip-where, cal-chip-tag, cal-chip-tag-text (words that end in “…” in a narrow chip), cal-chip-ready · touch drag: cal-chip-ghost (the copy that follows the finger) · cal-views (the view switcher, one row on a phone) · cal-key, cal-key-icon, cal-key-count · cal-month, cal-week, cal-cell, cal-daynum · compact month (phone, or a touch phone sideways): cal-cell-month, cal-cell-head, cal-cell-pick, cal-cell-dots, cal-cell-chips, cal-cell-more, cal-day-list · moving with taps: cal-move, cal-move-form, cal-move-touch, cal-hint-drag, cal-hint-tap. Parts: Chip in calendar/chip.tsx, Filters in calendar/month-view.tsx, ChannelTile, STATUS_ICON from lib/calendar-icons.ts
          </p>
          <Code>{`<Chip e={entry} href={href} layout="card" />\n<ChannelTile channel="whatsapp" size={22} />`}</Code>
        </Section>

        <Section id="frame" title="Picture and video frame" intro="One rounded box with a thin ring of colour and a soft glow. The ring is drawn over the picture's own edge, so the two can never drift apart. Keep it flat: never tilt it in 3D while people look at it.">
          <div className="max-w-xl">
            <div className="mos-frame">
              <Image src="/landing/tour-poster.webp" alt="" width={1920} height={1200} unoptimized className="h-auto w-full" />
            </div>
          </div>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            mos-frame: put the picture, or a poster image and its video, straight inside. Colours: --mos-frame-ring, --mos-frame-glow; corner: --mos-frame-radius. Add mos-frame-tall when the video also has a tall copy: on a phone held upright the frame is 9:16, everywhere else 16:9.
          </p>
          <Code>{`<div className="mos-frame">\n  <Image src="…" alt="…" width={1920} height={1200} className="h-auto w-full" />\n</div>`}</Code>
        </Section>

        <Section id="preview" title="Page preview" intro="A page shown in a sandboxed frame, with a thin edge and room inside, the same in light and dark.">
          <iframe title="Example page preview" sandbox="" srcDoc={PREVIEW_EXAMPLE} className="mos-preview" />
          <p className="mt-3 text-[0.8125rem] text-fg-muted">mos-preview: put it on the iframe. The frame&apos;s page should be see-through (background: transparent).</p>
          <Code>{`<iframe title="…" sandbox="" srcDoc={html} className="mos-preview" />`}</Code>
        </Section>

        <Section id="videos" title="Videos" intro="The Academy's parts: how far along someone is, a video's cover in a tile, and the chapter list beside the player.">
          <div className="grid gap-4 md:grid-cols-3">
            <Card className="flex flex-col gap-3">
              <p className="font-semibold">mos-meter</p>
              <div className="mos-meter" style={{ "--at": 0.4 } as CSSProperties} role="img" aria-label="4 of 10 finished" />
              <p className="text-[0.8125rem] text-fg-muted">Set --at from 0 to 1 on the bar.</p>
            </Card>
            <Card className="flex flex-col gap-3">
              <p className="font-semibold">mos-cover</p>
              <span className="mos-cover">
                <span className="mos-cover-art">
                  <Art name="compass" size={64} />
                </span>
                <span className="mos-cover-done">Finished</span>
                <span className="mos-cover-time">4:12</span>
              </span>
              <p className="text-[0.8125rem] text-fg-muted">mos-cover-art without a poster yet; mos-cover-time, mos-cover-done on top.</p>
            </Card>
            <Card className="flex flex-col gap-3">
              <p className="font-semibold">mos-chapters</p>
              <ol className="mos-chapters">
                <li>
                  <button type="button" className="mos-chapter">
                    <span>0:00</span>
                    <span>Why goals come first</span>
                  </button>
                </li>
                <li>
                  <button type="button" className="mos-chapter" aria-current="true">
                    <span>1:05</span>
                    <span>The steps to a sale</span>
                  </button>
                </li>
              </ol>
              <p className="text-[0.8125rem] text-fg-muted">The one playing has aria-current=&quot;true&quot;. A video sits straight inside mos-frame.</p>
            </Card>
          </div>
          <Code>{`<div className="mos-meter" style={{ "--at": 0.4 }} />\n<span className="mos-cover"><img …/><span className="mos-cover-time">4:12</span></span>\n<ol className="mos-chapters"><li><button className="mos-chapter" aria-current="true">…</button></li></ol>`}</Code>
        </Section>

        <Section
          id="clips"
          title="Clips"
          intro="Clip Mine's parts: short clips as tall phone screens in a reel, the whole long video as one bar with a mark where each clip sits, the steps of a run, and the drop zone for a long file."
        >
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="flex flex-col gap-3">
              <p className="font-semibold">mos-reel, mos-clip, mos-clip-screen, mos-clip-pin, mos-clip-wait</p>
              <ul className="mos-reel">
                <li className="mos-clip">
                  <span className="mos-clip-screen">
                    <span className="mos-clip-wait">
                      Why do small hotels lose money in the monsoon?
                      <small>Ready</small>
                    </span>
                    <span className="mos-clip-pin" data-side="start">
                      #1
                    </span>
                    <span className="mos-clip-pin" data-side="end">
                      86
                    </span>
                  </span>
                  <span className="mos-clip-hook">Why do small hotels lose money in the monsoon?</span>
                  <span className="mos-clip-meta">0:14–0:46 · 32 s</span>
                </li>
                <li className="mos-clip" data-state="dropped">
                  <span className="mos-clip-screen">
                    <span className="mos-clip-wait" data-busy="">
                      Never post your prices first
                      <small>Being cut</small>
                    </span>
                  </span>
                  <span className="mos-clip-hook">Never post your prices first</span>
                  <span className="mos-clip-meta">data-state=&quot;dropped&quot; fades the screen</span>
                </li>
              </ul>
              <p className="text-[0.8125rem] text-fg-muted">A video or img goes straight inside mos-clip-screen. mos-clip-wait with data-busy shows a moving line.</p>
            </Card>
            <div className="flex flex-col gap-4">
              <Card className="flex flex-col gap-3">
                <p className="font-semibold">mos-moments, mos-moment, mos-moments-scale</p>
                <div className="mos-moments" role="img" aria-label="Three clips in a 12 minute video">
                  <span className="mos-moment" style={{ "--at": 0.05, "--w": 0.08 } as CSSProperties}>1</span>
                  <span className="mos-moment" aria-current="true" style={{ "--at": 0.4, "--w": 0.06 } as CSSProperties}>2</span>
                  <span className="mos-moment" style={{ "--at": 0.78, "--w": 0.1 } as CSSProperties}>3</span>
                </div>
                <div className="mos-moments-scale">
                  <span>0:00</span>
                  <span>6:00</span>
                  <span>12:00</span>
                </div>
                <p className="text-[0.8125rem] text-fg-muted">Set --at (start) and --w (length) from 0 to 1 on each mark.</p>
              </Card>
              <Card className="flex flex-col gap-3">
                <p className="font-semibold">mos-run, mos-run-step</p>
                <ol className="mos-run">
                  <li className="mos-run-step" data-state="done">Checking</li>
                  <li className="mos-run-step" data-state="done">Hearing</li>
                  <li className="mos-run-step" data-state="now">Finding</li>
                  <li className="mos-run-step" data-state="todo">Cutting</li>
                  <li className="mos-run-step" data-state="stopped">Stopped</li>
                </ol>
                <p className="text-[0.8125rem] text-fg-muted">data-state: done, now, todo or stopped.</p>
              </Card>
              <Card className="flex flex-col gap-3">
                <p className="font-semibold">mos-video-drop</p>
                <label className="mos-video-drop">
                  <input type="file" accept="video/mp4" aria-label="Example drop zone" />
                  <span className="font-semibold">Drop your long video here, or choose it</span>
                  <span className="text-[0.8125rem] text-fg-muted">data-chosen once a file is picked; data-over while one is dragged over.</span>
                </label>
              </Card>
            </div>
          </div>
          <Code>{`<ul className="mos-reel"><li className="mos-clip"><span className="mos-clip-screen"><video …/><span className="mos-clip-pin" data-side="start">#1</span></span>…</li></ul>\n<div className="mos-moments"><a className="mos-moment" style={{ "--at": 0.4, "--w": 0.06 }}>2</a></div>\n<ol className="mos-run"><li className="mos-run-step" data-state="now">Finding</li></ol>`}</Code>
        </Section>

        <Section
          id="course"
          title="Course"
          intro="A course you follow from start to end: its chapters as a path with what is done and what is next, a lesson as a row, the parts of a lesson's class, and what a video offers when it ends."
        >
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="flex flex-col gap-4">
              <p className="font-semibold">mos-path, mos-node, mos-lesson</p>
              <ol className="mos-path">
                <li className="mos-path-step" data-state="done">
                  <span className="mos-node" data-state="done" aria-hidden="true">
                    <Check className="size-4" strokeWidth={3} />
                  </span>
                  <div className="min-w-0">
                    <p className="text-[0.8125rem] font-medium text-fg-muted">Chapter 1 · 1 of 1 finished</p>
                    <p className="text-[1.0625rem] font-semibold">A chapter that is finished</p>
                  </div>
                  <div className="mos-path-wide">
                    <div className="tile mos-lesson" data-state="done">
                      <span className="mos-cover mos-lesson-cover">
                        <span className="mos-cover-art">
                          <Art name="compass" size={40} />
                        </span>
                      </span>
                      <span className="mos-lesson-words">
                        <span className="mos-lesson-kicker">
                          <span>Lesson 1</span>
                          <span>6 min</span>
                          <span className="mos-lesson-done">
                            <Check aria-hidden="true" className="size-3" strokeWidth={3} />
                            Finished
                          </span>
                        </span>
                        <span className="mos-lesson-title">You are the marketing director now</span>
                        <span className="mos-lesson-summary">The four decisions a director keeps.</span>
                      </span>
                    </div>
                  </div>
                </li>
                <li className="mos-path-step" data-state="current">
                  <span className="mos-node" data-state="current" aria-hidden="true">
                    2
                  </span>
                  <div className="min-w-0">
                    <p className="text-[0.8125rem] font-medium text-fg-muted">Chapter 2</p>
                    <p className="text-[1.0625rem] font-semibold">The chapter being worked on</p>
                  </div>
                  <div className="mos-path-wide">
                    <div className="tile mos-lesson" data-state="next">
                      <span className="mos-cover mos-lesson-cover">
                        <span className="mos-cover-art">
                          <Art name="message-quote" size={40} />
                        </span>
                      </span>
                      <span className="mos-lesson-words">
                        <span className="mos-lesson-kicker">
                          <span>Lesson 2</span>
                          <span className="mos-lesson-next">Up next</span>
                        </span>
                        <span className="mos-lesson-title">Ask a question that ends in a decision</span>
                        <span className="mos-lesson-summary">The lesson to open next has a ring.</span>
                      </span>
                    </div>
                  </div>
                </li>
                <li className="mos-path-step">
                  <span className="mos-node" aria-hidden="true">
                    3
                  </span>
                  <div className="min-w-0">
                    <p className="text-[0.8125rem] font-medium text-fg-muted">Chapter 3</p>
                    <p className="text-[1.0625rem] font-semibold">A chapter still ahead</p>
                  </div>
                </li>
              </ol>
              <p className="text-[0.8125rem] text-fg-muted">
                data-state on mos-path-step and mos-node: done, current, or none. mos-path-wide holds the lessons (full
                width on a phone). mos-lesson goes on a tile; data-state=&quot;next&quot; rings it. mos-node-sm is the small
                number beside a heading.
              </p>
            </Card>
            <div className="flex flex-col gap-4">
              <Card className="flex flex-col gap-3">
                <div className="flex items-center gap-3">
                  <span className="mos-node mos-node-sm" aria-hidden="true">
                    2
                  </span>
                  <p className="font-semibold">mos-brief</p>
                </div>
                <blockquote className="mos-brief">
                  We are a family travel agency in Pune. What is the first step I should take, and on which page?
                </blockquote>
                <p className="text-[0.8125rem] text-fg-muted">Words to copy and give to the AI. Line breaks are kept.</p>
              </Card>
              <Card className="flex flex-col gap-3">
                <p className="font-semibold">mos-checks</p>
                <ul className="mos-checks">
                  <li>It serves the goal you set, by its date.</li>
                  <li>Every number says where it came from.</li>
                </ul>
              </Card>
              <Card className="flex flex-col gap-3">
                <p className="font-semibold">mos-upnext</p>
                <div className="mos-frame aspect-video">
                  <div className="mos-upnext">
                    <span className="mos-upnext-count" style={{ "--at": 0.625 } as CSSProperties} aria-hidden="true">
                      5
                    </span>
                    <p className="mos-upnext-kicker">Up next · Lesson 8 of 48</p>
                    <p className="mos-upnext-title">Find the groups hiding in your customers</p>
                    <div className="mos-upnext-actions">
                      <Button type="button">Play now</Button>
                      <Button type="button" variant="secondary">
                        Cancel
                      </Button>
                    </div>
                  </div>
                </div>
                <p className="text-[0.8125rem] text-fg-muted">
                  Over a video that has ended, inside mos-frame. Set --at on mos-upnext-count from 1 down to 0 as the
                  seconds run out.
                </p>
              </Card>
            </div>
          </div>
          <Code>{`<ol className="mos-path">\n  <li className="mos-path-step" data-state="current">\n    <span className="mos-node" data-state="current">2</span>\n    <div>…chapter…</div>\n    <ul className="mos-path-wide"><li><a className="tile tile-link mos-lesson" data-state="next">\n      <span className="mos-cover mos-lesson-cover">…</span>\n      <span className="mos-lesson-words"><span className="mos-lesson-kicker">Lesson 2 <span className="mos-lesson-next">Up next</span></span>\n        <span className="mos-lesson-title">…</span><span className="mos-lesson-summary">…</span></span>\n    </a></li></ul>\n  </li>\n</ol>\n<blockquote className="mos-brief">…</blockquote>\n<ul className="mos-checks"><li>…</li></ul>\n<div className="mos-frame"><video …/><div className="mos-upnext"><span className="mos-upnext-count" style={{ "--at": 0.6 }}>5</span>\n  <p className="mos-upnext-kicker">…</p><p className="mos-upnext-title">…</p><div className="mos-upnext-actions">…</div></div></div>`}</Code>
        </Section>

        <Section
          id="numbers"
          title="Numbers"
          intro="Key numbers the Apple Card way: one big number, a quiet label, the change in a tinted pill, two bars for now against before, and an activity list for the rest. Results and Money use them."
        >
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
            <article className="mos-card-hero flex flex-col gap-3">
              <span className="mos-figure-label">mos-card-hero · mos-figure-label</span>
              <span className="mos-figure-value">₹12,33,114</span>
              <span className="mos-figure-foot">
                <span className="mos-delta" data-tone="success">
                  ↑ Up 9.6%
                </span>
                <span>mos-figure-foot · mos-delta data-tone=&quot;success&quot;</span>
              </span>
              <div className="mos-pair" role="img" aria-label="Now against before">
                <span className="mos-pair-now" style={{ "--share": "100%" } as CSSProperties} />
                <span className="mos-pair-before" style={{ "--share": "91%" } as CSSProperties} />
              </div>
              <code className="font-mono text-[0.75rem] text-fg-muted">mos-pair · mos-pair-now · mos-pair-before (--share)</code>
            </article>
            <ul className="mos-ledger">
              {(
                [
                  ["1", "₹", "Ad spend", "mos-ledger-row · mos-ledger-mark data-hue=1", "₹51,795", "neutral", "No comparison"],
                  ["2", "☺", "Cost to win a new customer", "mos-ledger-name · mos-ledger-note", "₹312", "danger", "↑ Up 4.0%"],
                  ["3", "#", "Orders", "mos-ledger-amount", "213", "success", "↑ Up 9.2%"],
                ] as const
              ).map(([hue, mark, name, note, amount, tone, delta]) => (
                <li key={name} className="mos-ledger-row">
                  <span className="mos-ledger-mark" data-hue={hue} aria-hidden="true">
                    {mark}
                  </span>
                  <span className="flex min-w-0 flex-col">
                    <span className="mos-ledger-name">{name}</span>
                    <span className="mos-ledger-note">{note}</span>
                  </span>
                  <span className="flex flex-col items-end gap-1">
                    <span className="mos-ledger-amount">{amount}</span>
                    <span className="mos-delta" data-tone={tone}>
                      {delta}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            <article className="mos-figure">
              <span className="mos-figure-label">mos-figure</span>
              <span className="mos-figure-value">6,25,570</span>
              <span className="mos-figure-foot">
                <span className="mos-delta" data-tone="danger">
                  ↓ Down 3.1%
                </span>
                <span>data-tone=&quot;danger&quot;</span>
              </span>
            </article>
          </div>
        </Section>
        <Section
          id="photo-wall"
          title="Photo wall"
          intro="Customers' own photos, each with its credit (Fan photos). mos-photo-wall is a grid of square mos-photo-wall-item tiles; mos-photo-wall-credit names who took it over the picture's foot. mos-photo-wall-empty stands in until the photo is in the library, and data-state=&quot;stopped&quot; greys one whose owner changed their mind."
        >
          <ul className="mos-photo-wall" data-testid="lib-photo-wall">
            <li className="mos-photo-wall-item">
              <span className="mos-photo-wall-empty">@goa_trips</span>
              <span className="mos-photo-wall-credit">
                @goa_trips<small>mos-photo-wall-empty</small>
              </span>
            </li>
            <li className="mos-photo-wall-item" data-state="stopped">
              <span className="mos-photo-wall-empty">@hill_days</span>
              <span className="mos-photo-wall-credit">
                @hill_days<small>data-state=&quot;stopped&quot;</small>
              </span>
            </li>
          </ul>
        </Section>
        <Section
          id="tables"
          title="Tables"
          intro="Wide tables on phones. mos-table-scroll is a box the table scrolls sideways in; the edge with more to see fades out, so a cut-off column reads as more this way. mos-table-stack, on the table, turns each row into a short list in a main column under 40rem: the first cell is the title and every other cell names its column from data-label."
        >
          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 sm:grid-cols-2">
            <Card className="@container/main flex max-w-xs flex-col gap-2">
              <span className="text-[0.8125rem] text-fg-muted">mos-table-scroll</span>
              <div className="mos-table-scroll" data-testid="lib-table-scroll">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left">
                      {["Period", "Spent", "Used", "Left"].map((h) => (
                        <th key={h} scope="col" className="px-3 py-2 whitespace-nowrap">
                          {h}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      {["1 Dec to 31 Dec", "₹41,200", "₹43,000", "₹7,000"].map((v) => (
                        <td key={v} className="px-3 py-2 whitespace-nowrap tabular-nums">
                          {v}
                        </td>
                      ))}
                    </tr>
                  </tbody>
                </table>
              </div>
            </Card>
            <Card className="@container/main flex max-w-xs flex-col gap-2">
              <span className="text-[0.8125rem] text-fg-muted">mos-table-stack · data-label</span>
              <table className="mos-table-stack w-full text-sm" data-testid="lib-table-stack">
                <thead>
                  <tr className="text-left">
                    {["Period", "Spent", "Used", "Left"].map((h) => (
                      <th key={h} scope="col" className="px-3 py-2">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[
                    ["1 Dec to 31 Dec", "₹41,200", "₹43,000", "₹7,000"],
                    ["1 Jan to 31 Jan", "₹0", "₹0", "₹50,000"],
                  ].map(([period, spent, used, left]) => (
                    <tr key={period}>
                      <td className="px-3 py-2">{period}</td>
                      <td data-label="Spent" className="px-3 py-2 tabular-nums">
                        {spent}
                      </td>
                      <td data-label="Used" className="px-3 py-2 tabular-nums">
                        {used}
                      </td>
                      <td data-label="Left" className="px-3 py-2 tabular-nums">
                        {left}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>
          <Code>{`<div className="mos-table-scroll">\n  <table className="mos-table-stack">…\n    <td data-label="Used">₹43,000</td>`}</Code>
        </Section>
        <Section
          id="drops"
          title="Drops and fixes"
          intro="When a key number falls: a soft red band on Results lists each drop, every row goes straight to its fix screen, and the fix screen shows what to do as cards with a 3D icon. The first card, the likeliest place to start, has an accent ring."
        >
          <div className="mos-drops">
            <span className="mos-figure-label">mos-drops · mos-drops-list · mos-drop · mos-drop-mark · mos-drop-name · mos-drop-note · mos-drop-go</span>
            <ul className="mos-drops-list">
              {(
                [
                  ["↓", "People who saw you", "↓ Down 40%", "A big drop on the 30 days before"],
                  ["!", "Website visits on Website", null, "Unusually low on 30 Nov: 5, usually 82 to 118"],
                ] as const
              ).map(([mark, name, delta, note]) => (
                <li key={name} className="min-w-0">
                  <a className="mos-drop" href="#drops">
                    <span className="mos-drop-mark" aria-hidden="true">
                      {mark}
                    </span>
                    <span className="flex min-w-0 flex-col gap-1">
                      <span className="mos-drop-name">{name}</span>
                      <span className="flex flex-wrap items-center gap-2">
                        {delta ? (
                          <span className="mos-delta" data-tone="danger">
                            {delta}
                          </span>
                        ) : null}
                        <span className="mos-drop-note">{note}</span>
                      </span>
                    </span>
                    <span className="mos-drop-go">Fix it ›</span>
                  </a>
                </li>
              ))}
            </ul>
          </div>
          <ul className="mos-fix-grid mt-4">
            {(
              [
                ["star", "Repeat what worked", "See which posts did better than usual and make one like them again.", true],
                ["calendar", "Plan more posts this month", "Fewer posts usually means fewer people see you.", false],
              ] as const
            ).map(([art, title, why, first]) => (
              <li key={title} className="min-w-0">
                <a className="mos-fix h-full" href="#drops" data-first={first ? "" : undefined}>
                  <Art name={art} size={56} className="mos-fix-icon" />
                  <span className="flex min-w-0 flex-col">
                    <span className="mos-fix-title">{title}</span>
                    <span className="mos-fix-why">{why}</span>
                    <span className="mos-fix-go">{first ? "Start here" : "Open"} ›</span>
                  </span>
                </a>
              </li>
            ))}
          </ul>
          <Code>{`<a className="mos-fix" data-first href="…">\n  <Art name="star" size={56} className="mos-fix-icon" />\n  <span><span className="mos-fix-title">…</span><span className="mos-fix-why">…</span><span className="mos-fix-go">Start here ›</span></span>\n</a>`}</Code>
        </Section>
        <Section id="map-grid" title="Map Grid" intro="Where a business comes on Google at each point round its shop: plain squares, never a map underneath (Google's terms). Each square says its position in words; data-band repeats it in colour (top, mid, low, out, none). The shop's square has data-centre. Google's credit uses mos-mapgrid-credit, untranslated.">
          <div className="flex flex-col gap-3">
            <div className="mos-mapgrid" style={{ "--size": 3 } as CSSProperties} role="list" aria-label="Sample grid">
              {(
                [
                  ["top", "2"],
                  ["mid", "5"],
                  ["low", "14"],
                  ["top", "1"],
                  ["top", "1"],
                  ["mid", "7"],
                  ["out", "60+"],
                  ["none", "–"],
                  ["low", "22"],
                ] as const
              ).map(([b, label], n) => (
                <span key={n} role="listitem" className="mos-mapgrid-cell" data-band={b} data-centre={n === 4 ? "true" : undefined}>
                  {label}
                </span>
              ))}
            </div>
            <div className="mos-mapgrid-legend">
              <span>
                <i className="mos-mapgrid-cell" data-band="top" /> Top 3
              </span>
              <span>
                <i className="mos-mapgrid-cell" data-band="out" /> Not listed
              </span>
            </div>
            <p className="text-[0.75rem]">
              Results from <span className="mos-mapgrid-credit" translate="no">Google Maps</span>
            </p>
          </div>
          <Code>{`<div className="mos-mapgrid" style={{ "--size": 7 }}>\n  <a className="mos-mapgrid-cell" data-band="top" data-centre="true">1</a>\n</div>\n<div className="mos-mapgrid-legend">…</div>\n<span className="mos-mapgrid-credit" translate="no">Google Maps</span>`}</Code>
        </Section>
        <Section
          id="paper"
          title="Newspaper"
          intro="The morning page, The Daily Grow: a front page in the serif, a masthead between two rules, stories in columns with a thin rule between them when there is room. Stories are plain columns on one card, never boxes in a box."
        >
          <div className="mos-paper">
            <span className="mos-figure-label">mos-paper · mos-masthead · mos-masthead-name · mos-masthead-line</span>
            <header className="mos-masthead">
              <span className="mos-masthead-name">The Daily Grow</span>
              <span className="mos-masthead-line">
                <span>Monday 28 December 2026</span>
                <span>Your business on one page, every morning</span>
              </span>
            </header>
            <span className="mos-figure-label">mos-story · mos-story-lead · mos-story-kicker · mos-story-head · mos-story-body</span>
            <article className="mos-story mos-story-lead">
              <span className="mos-story-kicker">Today</span>
              <h3 className="mos-story-head">Decide the 2 waiting approvals</h3>
              <p className="mos-story-body">Work waits for a person, and an approval expires if nobody decides.</p>
            </article>
            <span className="mos-figure-label">mos-paper-columns (mos-paper-columns-3) · mos-story-list · mos-story-row</span>
            <div className="mos-paper-columns mos-paper-columns-3">
              {(["Yesterday", "Money", "Trending"] as const).map((kicker) => (
                <article key={kicker} className="mos-story">
                  <span className="mos-story-kicker">{kicker}</span>
                  <h3 className="mos-story-head">A headline</h3>
                  <div className="mos-story-list">
                    <div className="mos-story-row">
                      <span>A line</span>
                      <span className="tabular-nums">12</span>
                    </div>
                    <div className="mos-story-row">
                      <span>Another line</span>
                      <span className="tabular-nums">—</span>
                    </div>
                  </div>
                </article>
              ))}
            </div>
          </div>
          <Code>{`<div className="mos-paper">\n  <header className="mos-masthead"><span className="mos-masthead-name">The Daily Grow</span><span className="mos-masthead-line"><span>…date…</span></span></header>\n  <div className="mos-paper-columns">\n    <article className="mos-story"><span className="mos-story-kicker">…</span><h2 className="mos-story-head">…</h2>…</article>\n  </div>\n</div>`}</Code>
        </Section>
        <Section
          id="kit"
          title="Feature kit"
          intro="The parts the new feature pages share (Spark Radar, The Daily Grow and the ones after them): panels in a grid, video tiles, bars against the usual, a dark why panel, lines in a table, a week strip, bars across, rows with a small picture, a trend line and big numbers. Pictures and numbers first, one surface per panel. The examples here use made-up sample numbers."
        >
          <div className="flex flex-col gap-6">
            <span className="mos-figure-label">mos-panels · mos-panel · mos-panel-head · mos-panel-title · mos-panel-count · mos-live</span>
            <div className="mos-panels">
              <section className="mos-panel">
                <div className="mos-panel-head">
                  <h3 className="mos-panel-title">Taking off</h3>
                  <span className="mos-panel-count">
                    <b>3</b>videos far above usual
                  </span>
                </div>
                <span className="mos-live">Watching 3 accounts</span>
                <span className="mos-live" data-tone="quiet">
                  Not watching yet
                </span>
                <span className="mos-live" data-tone="warning">
                  Sample numbers
                </span>
              </section>
              <section className="mos-panel">
                <span className="mos-figure-label">mos-quiet</span>
                <p className="mos-quiet">Nothing was published yesterday.</p>
                <span className="mos-figure-label">mos-quiet-rows · mos-quiet-row · mos-quiet-row-head · mos-quiet-row-body</span>
                <div className="mos-quiet-rows">
                  <div className="mos-quiet-row">
                    <Art name="calendar" size={32} />
                    <span>
                      <span className="mos-quiet-row-head">Nothing planned</span>
                      <span className="mos-quiet-row-body">A free day: Plan my month can fill it.</span>
                    </span>
                    <a className="text-sm font-medium text-accent" href="#kit">
                      Calendar ›
                    </a>
                  </div>
                </div>
              </section>
            </div>

            <span className="mos-figure-label">
              mos-vtiles · mos-vtile (data-hue 0–5, data-chosen) · mos-vtile-face · mos-vtile-chips · mos-vchip (data-tone grow, demo) · mos-vtile-line · mos-vtile-cap
            </span>
            <ul className="mos-vtiles">
              {["I stopped meal prepping on Sundays", "I tried the cheapest flight for a month", "Why does nobody talk about this?"].map((line, i) => (
                <li key={line}>
                  <span className="mos-vtile" data-hue={i * 2} data-chosen={i === 0 ? "" : undefined}>
                    <span className="mos-vtile-face">
                      <span className="mos-vtile-chips">
                        <span className="mos-vchip" data-tone="grow">
                          {["6.5×", "6.1×", "4.4×"][i]} usual
                        </span>
                        <span className="mos-vchip" data-tone="demo">
                          Demo
                        </span>
                      </span>
                      <span className="flex flex-col gap-1.5">
                        <span className="mos-vtile-line">{line}</span>
                        <span className="mos-vchip self-start">▶ {["64.7K", "60.1K", "27.9K"][i]}</span>
                      </span>
                    </span>
                    <span className="mos-vtile-cap">
                      <span>@sample_account</span>
                    </span>
                  </span>
                </li>
              ))}
            </ul>

            <span className="mos-figure-label">mos-spot · mos-spot-story · mos-why · mos-why-title · mos-why-meter (--at 0–1) · mos-why-chips · mos-why-list · mos-why-note</span>
            <div className="mos-spot-story">
              <div className="mos-why">
                <p className="mos-why-title">✦ What was different</p>
                <p className="text-[0.8125rem]">64,736 views, 6.54× its usual views of 9,895</p>
                <div className="mos-why-meter" style={{ "--at": 0.65 } as CSSProperties} />
                <p className="mos-why-chips">
                  <span>29 s</span>
                  <span>2,201 likes</span>
                </p>
                <ul className="mos-why-list">
                  <li>It opens with a first-person story; 1 of its 17 other videos does.</li>
                  <li>It runs 29 s, shorter than its usual 57 s.</li>
                </ul>
                <p className="mos-why-note">What stood out, not proof of why it worked.</p>
              </div>
              <figure className="flex flex-col gap-1.5">
                <span className="mos-figure-label">mos-bars (--usual) · mos-col (--h, data-standout, data-chosen) · mos-bars-usual · mos-bars-axis</span>
                <div className="mos-bars" style={{ "--usual": "15%" } as CSSProperties}>
                  {[14, 18, 12, 20, 16, 100, 13, 19, 15, 17].map((h, i) => (
                    <span
                      key={i}
                      className="mos-col"
                      data-standout={h === 100 ? "" : undefined}
                      data-chosen={h === 100 ? "" : undefined}
                      style={{ "--h": `${h}%` } as CSSProperties}
                    />
                  ))}
                  <span className="mos-bars-usual">
                    <span>usual 9.9K</span>
                  </span>
                </div>
                <span className="mos-bars-axis">
                  <span>Older</span>
                  <span>Newest</span>
                </span>
              </figure>
            </div>

            <span className="mos-figure-label">mos-front · mos-front-number</span>
            <div className="mos-front">
              <div className="mos-story mos-story-lead">
                <span className="mos-story-kicker">Yesterday&apos;s big story</span>
                <h3 className="mos-story-head">Times shown up 247.6% on the day before</h3>
              </div>
              <span className="mos-front-number">17,809</span>
            </div>

            <span className="mos-figure-label">mos-inline-form (an ActionForm with one field: field and button on one line)</span>
            <form className="mos-inline-form" action="#kit">
              <div className="flex flex-col gap-1.5">
                <label className="text-[0.8125rem] font-medium" htmlFor="kit-handle">
                  Handle
                </label>
                <Input id="kit-handle" />
              </div>
              <div>
                <Button type="button">Watch</Button>
              </div>
            </form>

            <span className="mos-figure-label">
              mos-board · mos-board-col · mos-board-head (data-stage,
              aria-current; mos-board-head-small) · mos-board-empty
            </span>
            <div className="mos-board">
              {(
                [
                  ["watching", "Just watching", 1],
                  ["ready", "Ready to buy", 1],
                  ["booked", "Call booked", 0],
                ] as const
              ).map(([stage, label, n]) => (
                <div key={stage} className="mos-board-col" data-stage={stage}>
                  <a
                    className="mos-board-head"
                    href="#kit"
                    aria-current={stage === "ready" ? "page" : undefined}
                  >
                    <span>{label}</span>
                    <b>{n}</b>
                  </a>
                  {n ? (
                    <ul className="flex flex-col gap-2">
                      <li
                        className="mos-lead"
                        data-stage={stage}
                        data-chosen={stage === "ready" ? "" : undefined}
                      >
                        <span
                          className="mos-avatar"
                          data-hue={stage === "ready" ? 2 : 1}
                          aria-hidden="true"
                        >
                          {stage === "ready" ? "P" : "R"}
                        </span>
                        <span className="min-w-0">
                          <span className="mos-lead-name">
                            {stage === "ready" ? "Priya N." : "Rahul S."}
                          </span>
                          <span className="mos-lead-meta">
                            Instagram · 2 signs, last 27 Dec
                          </span>
                        </span>
                        <q className="mos-lead-quote">
                          How much for two nights in Goa?
                        </q>
                        <p className="mos-lead-why text-fg-muted">
                          Asked the price.
                        </p>
                        <div className="mos-lead-foot">
                          <span className="mos-tag">{label}</span>
                          <span className="mos-tag" data-tone="demo">
                            Sample
                          </span>
                        </div>
                      </li>
                    </ul>
                  ) : (
                    <p className="mos-board-empty">Booked calls show here.</p>
                  )}
                </div>
              ))}
            </div>
            <div className="flex gap-2">
              <a
                className="mos-board-head mos-board-head-small"
                data-stage="won"
                href="#kit"
              >
                <span>Won</span>
                <b>4</b>
              </a>
              <a
                className="mos-board-head mos-board-head-small"
                data-stage="lost"
                href="#kit"
              >
                <span>Lost</span>
                <b>1</b>
              </a>
            </div>
            <span className="mos-figure-label">
              mos-lead (data-chosen) · mos-avatar (data-hue 0–5, mos-avatar-badge for the channel) · mos-lead-name
              · mos-lead-meta · mos-lead-quote · mos-lead-why · mos-lead-foot ·
              mos-tag (data-tone good, warning, demo)
            </span>
            <div className="flex flex-wrap gap-2">
              {[0, 1, 2, 3, 4, 5].map((h) => (
                <span key={h} className="mos-avatar" data-hue={h}>
                  {"ABCDEF"[h]}
                </span>
              ))}
              <span className="mos-avatar" data-hue={2}>
                K
                <ChannelLogo channel="instagram" tile size={18} className="mos-avatar-badge" />
              </span>
              <span className="mos-tag" data-tone="good">
                Call Tue, 10:30 am
              </span>
              <span className="mos-tag" data-tone="warning">
                Follow up today
              </span>
            </div>
            <span className="mos-figure-label">
              mos-week with mos-week-calls · mos-call (booked calls by day)
            </span>
            <ol className="mos-week">
              <li className="mos-week-day">
                <span className="mos-week-name">Mon 29</span>
                <ul className="mos-week-calls">
                  <li className="mos-call">
                    <b>10:30 am</b>
                    <span>Priya N.</span>
                  </li>
                  <li className="mos-call">
                    <b>4:00 pm</b>
                    <span>Anil K.</span>
                  </li>
                </ul>
              </li>
              <li className="mos-week-day" data-empty="">
                <span className="mos-week-name">Tue 30</span>
                <span className="mos-week-slot">No calls</span>
              </li>
            </ol>

            <span className="mos-figure-label">mos-figure-icon (a small picture before a big number&apos;s label)</span>
            <div className="mos-figure">
              <span className="mos-figure-label">
                <Check className="mos-figure-icon" aria-hidden="true" />
                Replied on its own
              </span>
              <span className="mos-figure-value">12</span>
            </div>
            <span className="mos-figure-label">mos-quiz-preview · mos-quiz-phone · mos-quiz-step · mos-quiz-answers · mos-quiz-answer (data-chosen)</span>
            <div className="mos-quiz-preview">
              <div className="mos-quiz-phone">
                <span className="mos-quiz-step">Question 1 of 3</span>
                <p className="font-semibold">Which trip suits you?</p>
                <ul className="mos-quiz-answers">
                  {["Beaches", "Hills", "Old towns"].map((a, i) => (
                    <li key={a} className="mos-quiz-answer" data-chosen={i === 0 ? "" : undefined}>
                      {a}
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            <span className="mos-figure-label">mos-script (words to read out loud)</span>
            <blockquote className="mos-script">“I am the person in these photos and this recording.”</blockquote>
            <span className="mos-figure-label">mos-photo-picks · mos-photo-pick · mos-photo-pick-face (lights up when ticked)</span>
            <ul className="mos-photo-picks">
              {["At the shop", "On the beach", "With a guest"].map((t, i) => (
                <li key={t}>
                  <label className="mos-photo-pick">
                    <input type="checkbox" defaultChecked={i === 0} />
                    <span className="mos-photo-pick-face mos-vtile" data-hue={i}>
                      <span className="mos-vtile-face h-full" />
                    </span>
                    <span>{t}</span>
                  </label>
                </li>
              ))}
            </ul>
            <span className="mos-figure-label">mos-portrait · mos-portrait-face · mos-portrait-name</span>
            <div className="mos-portrait">
              <span className="mos-portrait-face mos-vtile" data-hue={2}>
                <span className="mos-vtile-face h-full" />
              </span>
              <span className="flex flex-col gap-2">
                <span className="mos-portrait-name">Asha</span>
                <span className="mos-live">Your own voice</span>
              </span>
            </div>

            <span className="mos-figure-label">mos-lines · mos-lines-row (data-chosen) · mos-lines-text · mos-lines-meta · mos-lines-num</span>
            <ul className="mos-lines">
              <li className="mos-lines-row" data-chosen="">
                <input type="checkbox" defaultChecked aria-label="Use this line" />
                <span>
                  <span className="mos-lines-text">“I stopped booking hotels on Sundays”</span>
                  <span className="mos-lines-meta">@sample_account on Instagram</span>
                </span>
                <span className="mos-lines-num">410K</span>
              </li>
              <li className="mos-lines-row">
                <input type="checkbox" aria-label="Use this line" />
                <span>
                  <span className="mos-lines-text">“3 beaches, 1 bus pass, 20 minutes”</span>
                  <span className="mos-lines-meta">Written by you</span>
                </span>
                <span className="mos-lines-num">260K</span>
              </li>
            </ul>

            <span className="mos-figure-label">mos-week · mos-week-day (data-empty) · mos-week-name · mos-week-slot</span>
            <ol className="mos-week">
              {["Day 1", "Day 2", "Day 3", "Day 4"].map((d, i) => (
                <li key={d} className="mos-week-day" data-empty={i > 1 ? "" : undefined}>
                  <span className="mos-week-name">{d}</span>
                  <span className="mos-week-slot">{i > 1 ? "Tick a line" : "“I stopped booking hotels on Sundays”"}</span>
                </li>
              ))}
            </ol>

            <div className="mos-panels">
              <section className="mos-panel">
                <span className="mos-figure-label">mos-hbars · mos-hbar (--share, data-tone quiet) · mos-hbar-name · mos-hbar-num</span>
                <div className="mos-hbars">
                  <div className="mos-hbar" style={{ "--share": "100%" } as CSSProperties}>
                    <span className="mos-hbar-name">Google Ads · 2 orders</span>
                    <span className="mos-hbar-num">₹12,961</span>
                  </div>
                  <div className="mos-hbar" data-tone="quiet" style={{ "--share": "68%" } as CSSProperties}>
                    <span className="mos-hbar-name">No visit we can trace · 2 orders</span>
                    <span className="mos-hbar-num">₹8,804</span>
                  </div>
                </div>
              </section>
              <section className="mos-panel">
                <span className="mos-figure-label">mos-thumb-row · mos-thumb (data-channel, data-size=&quot;lg&quot;) · mos-thumb-title · mos-thumb-meta</span>
                <div className="mos-thumb-row">
                  <span className="mos-thumb" data-size="lg" data-channel="instagram">
                    <Inbox aria-hidden="true" />
                  </span>
                  <span>
                    <span className="mos-thumb-title">Five hill stations under three hours away</span>
                    <span className="mos-thumb-meta">Sat, 2 Jan, 10:00 · Instagram post</span>
                  </span>
                  <span className="mos-lines-num">Ready</span>
                </div>
                <div className="mos-thumb-row">
                  <span className="mos-thumb" data-channel="instagram">
                    <Inbox aria-hidden="true" />
                  </span>
                  <span>
                    <span className="mos-thumb-title">Sunday prep is a trap</span>
                    <span className="mos-thumb-meta">Instagram · 2 hours left</span>
                  </span>
                  <span className="mos-lines-num">12.4K</span>
                </div>
              </section>
              <section className="mos-panel">
                <span className="mos-figure-label">mos-spark-box · mos-spark · mos-spark-fill · mos-spark-line · mos-spark-pin (--x, --y)</span>
                <div className="mos-spark-box">
                  <svg className="mos-spark" viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
                    <path className="mos-spark-fill" d="M0 30 L20 26 L40 28 L60 18 L80 20 L100 6 L100 40 L0 40 Z" />
                    <path className="mos-spark-line" d="M0 30 L20 26 L40 28 L60 18 L80 20 L100 6" />
                  </svg>
                  <span className="mos-spark-pin" style={{ "--x": "100%", "--y": "15%" } as CSSProperties} />
                </div>
              </section>
              <section className="mos-panel">
                <span className="mos-figure-label">mos-figures (each a mos-figure)</span>
                <div className="mos-figures">
                  <div className="mos-figure">
                    <span className="mos-figure-label">Times shown</span>
                    <span className="mos-figure-value">48,200</span>
                  </div>
                  <div className="mos-figure">
                    <span className="mos-figure-label">Booked calls</span>
                    <span className="mos-figure-value">6</span>
                  </div>
                </div>
              </section>
            </div>
          </div>
        </Section>
        <Section
          id="flow"
          title="How it works"
          intro="The journey from setup to results: 3D pictures on a dotted road, a dot for each step's state, and a row per channel that opens to its journey. The How it works page and Home use them."
        >
          <div className="flex flex-col gap-6">
            <FlowRoad />
            <FlowRoad small />
            <FlowKey />
            <FlowMap
              rows={flowRows([
                { channel: "instagram", data_realm: "live", status: "connected" },
                { channel: "whatsapp", data_realm: "demo", status: "connected" },
              ]).slice(0, 7)}
              base="#flow"
              open="instagram"
            />
            <FlowLater />
            <code className="font-mono text-[0.75rem] text-fg-muted">
              mos-flow-road (data-size=small) · mos-flow-stop · mos-flow-stop-label · mos-flow-stop-hint · mos-flow-key ·
              mos-flow-dot (data-state=live|practice|you|todo|none) · mos-flow-map · mos-flow-legend (the key line of step pictures on a narrow map) · mos-flow-head · mos-flow-head-step ·
              mos-flow-head-label (the step name under its picture on a wide map) · mos-flow-row ·
              mos-flow-channel · mos-flow-channel-name · mos-flow-logo (data-channel, data-art) · mos-flow-detail ·
              mos-flow-cards · mos-flow-card · mos-flow-card-label · mos-flow-card-words · mos-flow-golive · mos-flow-later
            </code>
          </div>
        </Section>

        <Section
          id="campaigns"
          title="Campaign tiles"
          intro="A campaign as one glass tile: its 3D picture, how far along it is, what it is for as chips, and pill actions. The Campaigns page uses them."
        >
          <div className="camp-stats">
            <div className="camp-stat">
              <Art name="rocket" size={40} />
              <div>
                <div className="camp-stat-number">3</div>
                <div className="camp-stat-label">camp-stats · camp-stat</div>
              </div>
            </div>
          </div>
          <article className="camp-tile mt-4" aria-label="Example campaign">
            <div className="camp-art">
              <Art name="megaphone" size={56} />
            </div>
            <div className="flex min-w-0 flex-col gap-0.5">
              <h3 className="camp-name">Monsoon escapes</h3>
              <p className="camp-meta">camp-tile · camp-art · camp-name · camp-meta</p>
            </div>
            <div className="camp-body">
              <div className="camp-time">
                <span className="camp-bar" aria-hidden="true">
                  <span style={{ width: "40%" }} />
                </span>
                <span>Day 12 of 30 (camp-time · camp-bar)</span>
              </div>
              <dl className="camp-chips">
                <dt className="sr-only">Goals</dt>
                <dd className="camp-chip">camp-chips · camp-chip</dd>
              </dl>
              <div className="camp-actions">
                <button type="button" className="camp-pill">
                  camp-actions · camp-pill
                </button>
              </div>
              <div className="camp-panel">
                <p className="camp-panel-title">camp-panel · camp-panel-title</p>
              </div>
            </div>
          </article>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">The form beside the list sits in camp-new with a camp-new-head.</p>
          <p className="mt-6 text-[0.8125rem] font-medium">Campaign creator: starting points and the posts it would plan</p>
          <div className="camp-starters mt-2">
            <button type="button" className="camp-starter" aria-pressed="true">
              <Art name="calendar" size={44} />
              <span>
                <span className="camp-starter-name">A weekly theme</span>
                <span className="camp-starter-hint">camp-starters · camp-starter (aria-pressed)</span>
              </span>
            </button>
            <button type="button" className="camp-starter" aria-pressed="false">
              <Art name="sparkles" size={44} />
              <span>
                <span className="camp-starter-name">Reveal a new product</span>
                <span className="camp-starter-hint">camp-starter-name · camp-starter-hint</span>
              </span>
            </button>
          </div>
          <ol className="camp-posts mt-4 max-w-md">
            <li className="camp-post">
              <span className="camp-post-number">1</span>
              <span className="camp-post-when">Fri, 25 Dec, 12:00 pm (camp-post-when)</span>
              <span className="camp-post-topic">Foodie Friday: 1 of 8 (camp-posts · camp-post · camp-post-topic)</span>
              <details>
                <summary>What the AI writer is told</summary>
                <p>camp-post-number, then details and summary inside camp-post.</p>
              </details>
            </li>
          </ol>
        </Section>

        <Section
          id="praise"
          title="Praise"
          intro="A customer's words as a card (PraiseCard, mos-praise) in the four looks of the post pictures: data-look night, paper, sky or leaf. mos-praise-big for a headline quote. The wall (mos-praise-wall) lays cards out in columns like notes on a board; mos-praise-picture shows a drawn post picture with the same corners."
        >
          <div className="mos-praise-wall" data-testid="lib-praise-wall">
            <PraiseCard big words="The staff were so kind and the breakfast was the best we have had." name="Asha K." rating={5} where="Google" when="Dec 2026" />
            <PraiseCard look="paper" words="Booked in two minutes." name={null} rating={5} where="Google" />
            <PraiseCard look="sky" words="Our trip to Goa was planned to the last detail." name="Ravi M." rating={4} where="Google" />
            <PraiseCard look="leaf" words="They called back within the hour." name="Neha S." rating={5} where={null} />
          </div>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            mos-praise-mark · mos-praise-stars · mos-praise-words · mos-praise-who · mos-praise-picture
          </p>
          <Code>{`<div className="mos-praise-wall">\n  <PraiseCard words="…" name="Asha K." rating={5} where="Google" look="night" />\n</div>\n<img className="mos-praise-picture" src={url} alt="…" />`}</Code>
        </Section>
        <Section
          id="studio"
          title="Studio"
          intro="The AI-first Studio's parts: a drop zone for inspirations (drag a picture in, or tap to choose one), an inspiration as a small card, an AI tool with its state said in words, and a text box whose words go to the AI, with Refine."
        >
          <div className="mos-dropzone" data-over="false">
            <strong>Drop a picture here</strong>
            <span>mos-dropzone · data-over=&quot;true&quot; while a file is held over it</span>
          </div>
          <div className="mos-dropzone mt-4" data-over="false" data-chosen="true">
            {/* eslint-disable-next-line @next/next/no-img-element -- an example picture */}
            <img src="/icon-192.png" alt="" className="mos-drop-thumb" />
            <strong className="mos-drop-file">their-diwali-reel.png</strong>
            <span>data-chosen=&quot;true&quot; with a picture chosen: mos-drop-thumb · mos-drop-file · mos-drop-buttons</span>
            <div className="mos-drop-buttons">
              <Button type="button" variant="secondary" size="sm">
                Choose another
              </Button>
              <Button type="button" variant="secondary" size="sm">
                Remove the picture
              </Button>
            </div>
          </div>
          <ul className="mos-inspos mt-4">
            <li className="mos-inspo">
              <span className="mos-inspo-kind">Something trending</span>
              <span className="mos-inspo-title">A GTA 6 style meme</span>
              <span className="mos-inspo-note">A long note shows four lines at most; the whole note is in the tooltip.</span>
              <span>mos-inspos · mos-inspo · mos-inspo-kind · mos-inspo-title · mos-inspo-note</span>
            </li>
          </ul>
          <div className="mos-scout mt-4">
            <span className="mos-inspo-title">What&apos;s coming up</span>
            <div>mos-scout · the trend scout&apos;s row: art, what it found, the button to ask</div>
          </div>
          <ul className="mos-tools mt-4">
            <li className="mos-tool">
              <span className="mos-tool-name">Claude Opus 5.5</span>
              <span>Writes your posts. mos-tools · mos-tool · mos-tool-name</span>
              <span className="mos-tool-state" data-state="on">
                On (mos-tool-state, data-state on, practice or off)
              </span>
            </li>
          </ul>
          <div className="mos-prompt mt-4">
            <div className="mos-prompt-head">
              <label htmlFor="lib-prompt" className="text-[0.8125rem] font-medium">
                What should your AI team make?
              </label>
              <button type="button" className="mos-prompt-refine">
                Refine
              </button>
            </div>
            <Textarea id="lib-prompt" rows={3} defaultValue="A cup of masala chai on a rainy window, soft morning light, the words “Monsoon Special” on the cup." />
            <p className="mos-prompt-said" data-tone="done">
              <span>Refined by your AI team. Added the light and the camera angle.</span>
              <button type="button" className="mos-prompt-undo">
                Undo
              </button>
            </p>
            <span className="text-[0.8125rem] text-fg-muted">
              mos-prompt · mos-prompt-head · mos-prompt-refine · mos-prompt-said (data-tone done or error) · mos-prompt-undo;
              data-busy=&quot;true&quot; while refining. The working part is PromptBox (components/prompt-box.tsx).
            </span>
          </div>
          <div className="mt-4 flex flex-col gap-2">
            <ul className="mos-create-files" aria-label="Files added (example)">
              <li className="mos-create-file">
                <span className="mos-create-file-video" aria-hidden="true">
                  <ImageOff className="size-6" />
                </span>
                <span className="mos-create-file-name">our-bag.png</span>
                <button type="button" className="mos-create-file-remove" aria-label="Remove our-bag.png">
                  ×
                </button>
              </li>
              <li className="mos-create-file" data-state="sending">
                <span className="mos-create-file-video" aria-hidden="true">
                  <Inbox className="size-6" />
                </span>
                <span className="mos-create-file-name">shop-walkthrough.mp4</span>
                <button type="button" className="mos-create-file-remove" aria-label="Remove shop-walkthrough.mp4">
                  ×
                </button>
              </li>
            </ul>
            <span className="text-[0.8125rem] text-fg-muted">
              mos-create-effort (the box&apos;s effort tiles: they share the row, one fact to a line) ·
              mos-create-files · mos-create-file (data-state sending or failed) · mos-create-file-video · mos-create-file-name ·
              mos-create-file-remove: the files in the Studio&apos;s one creation box (components/create-box.tsx), next to mos-drop,
              mos-chips for its links, Segmented for what to make and OptionTiles for the effort.
            </span>
          </div>
        </Section>

        <Section
          id="landing"
          title="Landing page"
          intro="The public landing page's own parts: the story sections, the live examples and the scroll motion. They sit inside an sg wrapper, which brings the landing colours (light and dark), so here they are shown on the landing page's own background."
        >
          <div className="sg overflow-hidden rounded-[28px] pb-16">
            <ProblemSection />
            <ProofSection />
            <HubSection />
            <div className="mx-auto mt-16 grid max-w-5xl grid-cols-[minmax(0,1fr)] gap-8 px-5">
              <Explainer label="Example: setting up a business" beats={EXPLAIN.setup} head={<StoryStepHead step={JOURNEY[0]!} left />}>
                <StoryDemo which="setup" />
              </Explainer>
            </div>
            {/* The Apple-style tiles (2026-12-29): one tile, a pair, and an example drawn as a tile. */}
            <div className="sgt-stack mt-16">
              <div className="sgt-lead">
                <h3 className="sgt-title">A heading over a group of tiles.</h3>
                <p className="sgt-sub">One short line under it.</p>
              </div>
              <div className="sgt-pair">
                <div className="sgt sgt-art-create">
                  <p className="sgt-eyebrow">sgt-art-create</p>
                  <p className="sgt-title">One headline.</p>
                  <p className="sgt-sub">One line, then one picture.</p>
                  <div className="sgt-links">
                    <a className="sgt-link" href="#landing">A text link ›</a>
                  </div>
                </div>
                <div className="sgt sgt-dark">
                  <p className="sgt-eyebrow">sgt-dark</p>
                  <p className="sgt-fig">71%</p>
                  <p className="sgt-quote">A short quote.</p>
                  <p className="sgt-note">Small print: the source.</p>
                </div>
              </div>
              <div className="sgt sgt-soft">
                <Explainer tile label="Example: setting up a business, as a tile" beats={EXPLAIN.setup} head={<p className="sgt-title">sgx-tile</p>}>
                  <StoryDemo which="setup" />
                </Explainer>
              </div>
              <div className="sgt sgt-art-plan sgt-art-publish sgt-art-ads sgt-art-results">
                <ul className="sgt-gets sgt-tools sgt-visual">
                  <li>sgt-gets · sgt-tools · sgt-visual</li>
                </ul>
              </div>
              {/* Mission control: the hero's black stage and orbit, the team band, the day row. */}
              <div className="sgt-mc sgt px-5 py-12">
                <p className="sgt-eyebrow">sgt-wide-only · sgt-swipe · sgt-mc · sgt-mc-bar · sgt-mc-gold · sgt-mc .sg-btn-ghost (the tour button on the stage) · sgt-mc-orbit · sgt-mc-core · sgt-mc-ring · sgt-mc-spot</p>
                <TeamOrbit />
              </div>
              <TeamBand />
              <p className="sgt-note mx-auto">sgt-mc-team · sgt-mc-count · sgt-mc-you · sgt-mc-flow · sgt-mc-flow-chief · sgt-mc-faces · sgt-mc-names · sgt-mc-num</p>
              <DayBand />
              <p className="sgt-note mx-auto">sgt-day · sgt-day-row · sgt-day-card · sgt-day-time · sgt-day-line · sgt-day-dawn · sgt-day-morning · sgt-day-noon · sgt-day-day · sgt-day-evening · sgt-day-night</p>
              <FourSteps />
              <p className="sgt-note mx-auto">sgt-hero-title · sgt-quiet · sgt-four · sgt-four-n</p>
              <DialScene />
              <p className="sgt-note mx-auto">sgt-dial · sgt-dial-track · sgt-dial-fill · sgt-dial-knob · sgt-dial-stops</p>
              <div className="sgt-faq">
                <details>
                  <summary>A question in one line (sgt-faq)</summary>
                  <p>Its answer, open on a press.</p>
                </details>
              </div>
            </div>
            <div className="mx-auto mt-16 grid max-w-5xl grid-cols-[minmax(0,1fr)] gap-8 px-5">
              <FeatureDemo art="plan" />
            </div>
          </div>
          <p className="mt-3 text-[0.8125rem] text-fg-muted">
            Parts: ProblemSection, ProofSection, HubSection from components/landing-story.tsx; StoryDemo, FeatureDemo,
            ControlDemo from components/landing-demos.tsx; Explainer from components/landing-explainer.tsx (an example that
            plays its beats by itself, words in lib/site-explainers.ts). The landing colours (--sg-*) come with the sg wrapper.
          </p>
          <p className="mt-3 text-[0.8125rem] font-medium">landing-explainer.css: self-playing examples and the rebuilt story</p>
          <code className="block font-mono text-[0.75rem] text-fg-muted">
            sgx · sgx-flip · sgx-dark · sgx-words · sgx-head · sgx-demo · sgx-beats · sgx-beat · sgx-beat-n · sgx-beat-say ·
            sgx-play · sgx-play-btn · sgx-play-note · sgs-problem · sgs-problem-words · sgs-monday · sgs-monday-head ·
            sgs-monday-list · sgs-monday-row · sgs-monday-time · sgs-monday-task · sgs-monday-end · sgs-cast · sgs-cast-member ·
            sgs-cast-art · sg-promises · sg-faq · sg-faq-item · sgx-tile · sgx-caption · sgd-stage (flattened inside a tile)
          </code>
          <p className="mt-3 text-[0.8125rem] font-medium">landing-story.css: the story and the examples</p>
          <code className="block font-mono text-[0.75rem] text-fg-muted">
            sg-cal-day · sg-flow · sg-flow-dot · sg-flow-shot · sg-flow-step · sg-flow-words · sg-marquee-track · sg-montage ·
            sg-montage-body · sg-montage-tile · sg-montage-title · sg-outcome · sg-outcome-sub · sg-outcomes · sg-story-step ·
            sgd-art-hand · sgd-art-outline · sgd-art-poster · sgd-art-serif · sgd-btn-small · sgd-cal · sgd-cal-badge ·
            sgd-cal-has-pic · sgd-cal-on · sgd-cal-pic · sgd-carousel-arrow · sgd-carousel-bar · sgd-carousel-dots ·
            sgd-carousel-note · sgd-carousel-strip · sgd-carousel-track · sgd-daily · sgd-daily-head · sgd-daily-note ·
            sgd-daily-post · sgd-daily-text · sgd-daily-title · sgd-daily-week · sgd-mk · sgd-mk-actions · sgd-mk-ad · sgd-mk-checks · sgd-mk-done · sgd-mk-facts · sgd-mk-kicker · sgd-mk-mark · sgd-mk-market · sgd-mk-name · sgd-mk-original · sgd-mk-places · sgd-mk-text · sgd-mk-version · sgd-mk-why · sgd-plan · sgd-post · sgd-post-ad · sgd-post-art ·
            sgd-post-avatar · sgd-post-bar · sgd-post-chat · sgd-post-cta · sgd-post-dots · sgd-post-email · sgd-post-head ·
            sgd-post-headline · sgd-post-kicker · sgd-post-line · sgd-post-url · sgd-post-web · sgd-post-word · sgd-post-words ·
            sgd-reel · sgd-reel-caption · sgd-reel-foot · sgd-reel-progress · sgd-reel-rail · sgd-reel-scene · sgd-reel-stage ·
            sgd-reel-tag · sgd-setup · sgd-setup-accounts · sgd-setup-answers · sgd-setup-finish · sgd-setup-grid ·
            sgd-setup-head · sgd-setup-ok · sgd-setup-scan · sgd-setup-site · sgd-setup-tag · sgd-slide · sgd-slide-centre ·
            sgd-slide-end · sgd-slide-fill · sgd-slide-pano · sgd-slide-start · sgd-slide-word · sgd-week · sgd-week-day ·
            sgd-week-drop · sgd-week-name · sgd-week-over · sgd-week-post · sgs-badge · sgs-badge-name · sgs-badge-role ·
            sgs-fig · sgs-hub · sgs-hub-check · sgs-hub-check-key ·
            sgs-hub-core · sgs-hub-key · sgs-hub-logo · sgs-hub-mark · sgs-hub-name ·
            sgs-hub-node · sgs-hub-node-soon · sgs-hub-ring · sgs-hub-soon · sgs-hub-soon-title · sgs-hub-upright · sgs-mark ·
            sgs-mark-initial · sgs-mark-more · sgs-mark-web · sgs-proof · sgs-proof-head · sgs-proof-says · sgs-proof-source
          </code>
          <p className="mt-3 text-[0.8125rem] font-medium">
            landing-motion.css: scroll motion (only when motion is on and the browser has scroll timelines)
          </p>
          <code className="block font-mono text-[0.75rem] text-fg-muted">
            sg-detail · sg-eyebrow · sg-gradient · sg-member · sg-pain · sg-pain-text · sg-power · sg-sky-page · sg-step ·
            sgm-chapnav · sgm-chapnav-n · sgm-chapters · sgm-expand · sgm-flow · sgm-from-left · sgm-from-right · sgm-head ·
            sgm-hub · sgm-hub-node · sgm-hub-soon · sgm-intro · sgm-intro-title · sgm-par · sgm-pin · sgm-pin-end · sgm-pin-item · sgm-pin-stage · sgm-pin-title ·
            sgm-progress · sgm-reveal · sgm-ring · sgm-ring-back · sgm-stage · sgm-stagger · sgm-tilt · sgm-zoom
          </code>
        </Section>
      </main>
    </div>
  );
}

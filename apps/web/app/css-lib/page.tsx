import {
  Badge,
  Button,
  Card,
  Carousel,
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
import { Inbox } from "lucide-react";
import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";

import { Art } from "@/components/art";
import { BrandMark } from "@/components/brand-mark";
import { FlowKey, FlowLater, FlowMap, FlowRoad } from "@/components/flow-map";
import { flowRows } from "@/lib/how-it-works";
import { SITE_NAME } from "@/lib/site";

export const metadata: Metadata = { title: "Design library" };

/** Every colour token, with what it is for. Values come from the theme, so the swatches follow light and dark. */
const COLOURS = [
  ["--mos-surface-muted", "Page"],
  ["--mos-surface-raised", "Cards"],
  ["--mos-surface", "Fields and menus"],
  ["--mos-border", "Lines"],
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
  ["text-[15px]", "Body 15"],
  ["text-sm", "Small 14"],
  ["text-[13px] text-fg-muted", "Hint 13"],
  ["text-[12px] text-fg-muted", "Caption 12"],
] as const;

function Section({ id, title, intro, children }: { id: string; title: string; intro: string; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-20">
      <h2 id={`${id}-title`} className="text-2xl font-semibold tracking-tight">
        {title}
      </h2>
      <p className="mt-1 mb-5 max-w-2xl text-[15px] text-fg-muted">{intro}</p>
      {children}
    </section>
  );
}

function Code({ children }: { children: string }) {
  return (
    <pre className="mt-3 overflow-x-auto rounded-xl bg-fg/[0.05] px-3.5 py-2.5 font-mono text-[12px] leading-relaxed text-fg">
      <code>{children}</code>
    </pre>
  );
}

const SECTIONS = [
  ["font", "Font"],
  ["colours", "Colours"],
  ["glass", "Glass"],
  ["buttons", "Buttons"],
  ["fields", "Fields"],
  ["choices", "Choices"],
  ["status", "Status"],
  ["cards", "Cards and tiles"],
  ["numbers", "Numbers"],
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
          <nav aria-label="Library sections" className="mos-segmented hidden md:inline-flex">
            {SECTIONS.map(([id, label]) => (
              <a key={id} href={`#${id}`}>
                {label}
              </a>
            ))}
          </nav>
        </div>
      </header>
      <main className="mx-auto flex max-w-6xl flex-col gap-14 px-5 py-10">
        <PageHeader
          title="Design library"
          description={`Every colour, font, surface and part that ${SITE_NAME} is built from, in one place. The app and the website both use it, so a change here changes everywhere.`}
        />
        <Card>
          <p className="text-[15px]">
            All styles come from <code className="font-mono text-[13px]">packages/ui/src/styles.css</code> and the
            parts in <code className="font-mono text-[13px]">@mos/ui</code>. A page imports them once:
          </p>
          <Code>{`@import "tailwindcss";\n@import "@mos/ui/styles.css";\n@source "../../../packages/ui/src";`}</Code>
          <p className="mt-3 text-[13px] text-fg-muted">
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
                <code className="font-mono text-[12px] text-fg-muted">{label}</code>
              </div>
            ))}
            <div className="mt-2 grid gap-3 border-t border-border/60 pt-4 sm:grid-cols-2">
              <div>
                <p className="text-lg">
                  Your posts went out <span className="mos-hand">on time</span>, every day.
                </p>
                <code className="font-mono text-[12px] text-fg-muted">mos-hand · Caveat, for a word or two</code>
              </div>
              <div>
                <p className="mos-premium text-[2rem] leading-tight">
                  Marketing, <em>handled</em>.
                </p>
                <code className="font-mono text-[12px] text-fg-muted">mos-premium · Instrument Serif, titles only</code>
              </div>
            </div>
            <Code>{`font-family: var(--font-sans);    /* Sora, then the device's own */\n<span className="mos-hand">on time</span>    /* var(--font-hand) */\n<h1 className="mos-premium">…</h1>          /* var(--font-premium) */`}</Code>
          </Card>
        </Section>

        <Section id="colours" title="Colours" intro="Apple's greys, emerald and gold buttons, and a soft wallpaper of five colours behind every screen.">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {COLOURS.map(([token, label]) => (
              <div key={token} className="mos-liquid rounded-2xl p-2.5">
                <span
                  aria-hidden="true"
                  className="block h-14 rounded-xl border border-border/60"
                  style={{ background: `var(${token})` }}
                />
                <p className="mt-2 text-[13px] font-medium">{label}</p>
                <code className="block truncate font-mono text-[11px] text-fg-muted">{token}</code>
              </div>
            ))}
          </div>
        </Section>

        <Section id="glass" title="Glass" intro="Liquid glass: see-through, frosted, with a bright rim and a shine on top. It needs the wallpaper behind it to show.">
          <div className="grid gap-4 md:grid-cols-3">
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
              <p className="mt-1 text-sm text-fg-muted">The top bar and the menu.</p>
              <Code>{`<header className="mos-bar …">`}</Code>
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
        </Section>

        <Section id="buttons" title="Buttons" intro="Pills. The main action is emerald with a gold rim and shine; there is one per screen.">
          <Card className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <Button>Start the guided setup</Button>
              <Button variant="secondary">Secondary</Button>
              <Button variant="ghost">Ghost</Button>
              <Button variant="danger">Pause brand</Button>
              <Button variant="link">Link</Button>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button size="sm">Small</Button>
              <Button size="md">Medium</Button>
              <Button size="lg">Large</Button>
              <Button disabled>Disabled</Button>
            </div>
            <Code>{`<Button>Save</Button>\n<Button variant="secondary" size="sm">Cancel</Button>`}</Code>
          </Card>
        </Section>

        <Section id="fields" title="Fields" intro="Rounded, see-through fields with a label above and help below.">
          <Card className="grid gap-4 md:grid-cols-2">
            <Field id="lib-name" label="Company name" hint="The name your customers know you by.">
              <Input id="lib-name" placeholder="Sunrise Holidays" />
            </Field>
            <Field id="lib-kind" label="Kind of goal">
              <Select id="lib-kind" defaultValue="sales">
                <option value="sales">Sales</option>
                <option value="leads">More enquiries</option>
              </Select>
            </Field>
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
                  { value: "auto", label: "Auto" },
                  { value: "light", label: "Light" },
                  { value: "dark", label: "Dark" },
                ]}
              />
            </FieldGroup>
            <Card className="flex flex-col gap-4">
              <div>
                <p className="mb-2 text-[13px] font-medium">mos-segmented (links, chosen one has aria-current=&quot;page&quot;)</p>
                <nav aria-label="Example status" className="mos-segmented">
                  <a href="#choices" aria-current="page">
                    Waiting
                  </a>
                  <a href="#choices">Approved</a>
                  <a href="#choices">Rejected</a>
                </nav>
              </div>
              <div>
                <p className="mb-2 text-[13px] font-medium">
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
                <p className="mb-2 text-[13px] font-medium">mos-segmented-even (fills the width) · mos-segmented-wrap (many options wrap)</p>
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
                <label htmlFor="lib-range" className="mb-2 block text-[13px] font-medium">
                  mos-range (a liquid glass slider; the filled part follows --value)
                </label>
                <input
                  id="lib-range"
                  type="range"
                  min={0}
                  max={100}
                  defaultValue={40}
                  className="mos-range max-w-sm"
                  style={{ ["--value" as string]: "40%" }}
                />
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
              <Code>{`<nav className="mos-segmented">\n  <Link href="?s=a" aria-current="page">A</Link>\n  <Link href="?s=b">B</Link>\n</nav>\n<button aria-pressed="true">Monthly</button>   /* inside mos-segmented */\n<input type="range" className="mos-range" style={{ "--value": "40%" }} />`}</Code>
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
            <div className="grid gap-3 md:grid-cols-2">
              <InlineAlert tone="info" title="A note" />
              <InlineAlert tone="success" title="Saved" />
              <InlineAlert tone="warning" title="Needs a look" />
              <InlineAlert tone="danger" title="Something went wrong" />
            </div>
            <Code>{`<Badge tone="success">Live</Badge>\n<InlineAlert tone="warning" title="…" />`}</Code>
          </Card>
        </Section>

        <Section id="cards" title="Cards and tiles" intro="Glass cards hold a topic; tiles are big tappable cards with a 3D picture.">
          <div className="grid gap-4 md:grid-cols-3">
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
                <span className="block text-[12px] text-fg-muted">The welcome screen&apos;s card and a business&apos;s initial</span>
              </span>
            </div>
          </div>
        </Section>
        <Section id="carousel" title="Carousel" intro="A row of cards that moves left and right: swipe, scroll or use the two glass buttons. The middle card is full size.">
          <div className="overflow-hidden rounded-[28px] bg-[#0c0f1d] py-4">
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
          <p className="mt-3 text-[13px] text-fg-muted">
            Carousel: mos-carousel, mos-carousel-track, mos-carousel-slide, mos-carousel-nav, mos-carousel-btn; on a dark band add mos-carousel-on-dark
          </p>
        </Section>

        <Section
          id="numbers"
          title="Numbers"
          intro="Key numbers the Apple Card way: one big number, a quiet label, the change in a tinted pill, two bars for now against before, and an activity list for the rest. Results and Money use them."
        >
          <div className="grid gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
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
              <code className="font-mono text-[12px] text-fg-muted">mos-pair · mos-pair-now · mos-pair-before (--share)</code>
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
            <code className="font-mono text-[12px] text-fg-muted">
              mos-flow-road (data-size=small) · mos-flow-stop · mos-flow-stop-label · mos-flow-stop-hint · mos-flow-key ·
              mos-flow-dot (data-state=live|practice|you|todo|none) · mos-flow-map · mos-flow-head · mos-flow-row ·
              mos-flow-channel · mos-flow-channel-name · mos-flow-logo (data-channel, data-art) · mos-flow-detail ·
              mos-flow-cards · mos-flow-card · mos-flow-card-label · mos-flow-card-words · mos-flow-golive · mos-flow-later
            </code>
          </div>
        </Section>
      </main>
    </div>
  );
}

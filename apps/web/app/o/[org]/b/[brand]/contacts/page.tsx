import {
  Badge,
  Button,
  Card,
  Disclosure,
  EmptyState,
  Field,
  InlineAlert,
  Input,
  PageHeader,
  Select,
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { CsvFileField } from "@/components/csv-file-field";
import { TickedBar } from "@/components/ticked-bar";
import { api, data, ownRoles } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  apiFilter,
  CONTACTS_PER_PAGE,
  everyoneLabel,
  filterOf,
  liftedLine,
  formatPhone,
  listHref,
  MAX_NAME,
  narrowed,
  pageLine,
  REACH_CHOICES,
  sampleTags,
  suppressionRow,
  unreachableBadge,
} from "@/lib/contacts";
import { count } from "@/lib/numbers";
import { defaultCallingCode } from "@/lib/preferences-server";
import { dateOnly } from "@/lib/when";
import { can, rightsIn, roleIn, whoCan } from "@/lib/roles";

import { addContact, importContacts, liftSuppression, retagContacts, suppressAddress } from "./actions";

const n = count;
const people = (v: number) => `${n(v)} ${v === 1 ? "contact" : "contacts"}`;
/** The "Tag several at once" form; the rows' tick boxes join it by this id. */
const BULK = "contacts-bulk";

/** A bounce or a spam complaint stays on the list; a stop sent by mistake may be lifted. */
const LIFTABLE = new Set(["unsubscribe", "whatsapp_opt_out", "manual"]);

/** The brand's contacts, their consent and the organization's suppression list (6.5.1, 6.5.2). */
export default async function Contacts({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{
    tag?: string | string[];
    q?: string | string[];
    reach?: string | string[];
    page?: string | string[];
    lifted?: string | string[];
    data?: string | string[];
  }>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const filter = filterOf(search);
  // After "Take off the list" (the lifted row and its form are gone): the answer goes here.
  const lifted = liftedLine(search.lifted);
  const { q, tag, page } = filter;
  const sample = filter.sample === true;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(listHref(base, filter, page));
  const me = await client.GET("/api/v1/me").then(data);
  const rights = rightsIn(me, org);
  // People's details: the page is not listed for other roles, and the API refuses them.
  if (!can(rights, "contacts.read")) {
    // A typed address says who may open it, as Export & delete and Activity history do.
    const who = whoCan("contacts.read", { roles: await ownRoles(client, org), reader: roleIn(me, org) });
    return (
      <>
        <PageHeader title="Contacts" />
        <EmptyState title={`${who} see contacts and leads.`} />
      </>
    );
  }
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateOnly(iso, zone);
  const path = { org_id: org, brand_id: brand };
  const calling = await defaultCallingCode(client, org);
  const query = apiFilter(filter);
  const [summary, contacts, matched, suppressions] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/summary", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts", {
        params: { path, query: { ...query, limit: CONTACTS_PER_PAGE, offset: (page - 1) * CONTACTS_PER_PAGE } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/count", { params: { path, query } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/suppressions", { params: { path, query: { limit: 50 } } }).then(data),
  ]);
  const demo = summary.demo;
  // The counts, the tag chips and the list cover the same people: real contacts, or the
  // sample (demo) ones when those are shown (rule 8: they never add to each other).
  const shown = sample ? { ...demo, tags: sampleTags(demo) } : summary;
  const tags = Object.entries(shown.tags);
  const total = matched.count;
  const pages = pageLine(total, page, contacts.length);
  const canExport = can(rights, "contacts.export");
  const isNarrowed = narrowed(filter);
  const stats = [
    { label: sample ? "Sample contacts" : "Contacts", value: shown.total, reach: "" },
    { label: "Can be emailed", value: shown.reachable.email ?? 0, reach: "email" },
    { label: "On WhatsApp", value: shown.reachable.whatsapp ?? 0, reach: "whatsapp" },
  ];
  const demoLine = `${people(demo.total)}, ${n(demo.reachable.email ?? 0)} can be emailed, ${n(demo.reachable.whatsapp ?? 0)} on WhatsApp`;

  return (
    <>
      <PageHeader
        title="Contacts"
        description="People you may email or message. Only with their agreement, and a stop is kept until they ask to come back."
        actions={
          <>
            <Sheet place="add-contact">
              <SheetTrigger asChild>
                <Button>Add a contact</Button>
              </SheetTrigger>
              <SheetContent aria-describedby="add-contact-about">
                <SheetHeader>
                  <SheetTitle>Add a contact</SheetTitle>
                  <SheetDescription id="add-contact-about">An email, a phone number or both.</SheetDescription>
                </SheetHeader>
                <div className="px-5 pb-6">
                  <ActionForm action={addContact.bind(null, org, brand)} submitLabel="Add contact">
                    <Field id="email" label="Email">
                      <Input id="email" name="email" type="email" maxLength={320} />
                    </Field>
                    <Field id="phone" label="Phone (optional)" hint={`No country code means +${calling}, your business's country.`}>
                      <Input id="phone" name="phone" maxLength={40} />
                    </Field>
                    <Field id="name" label="Name (optional)">
                      <Input id="name" name="name" maxLength={MAX_NAME} />
                    </Field>
                    <Field id="tags" label="Tags (optional)" hint="Comma separated.">
                      <Input id="tags" name="tags" maxLength={400} placeholder="monsoon, delhi" />
                    </Field>
                    <label className="flex items-center gap-2 text-sm">
                      <input type="checkbox" name="email_opt_in" /> Agreed to marketing email
                    </label>
                    <Disclosure label="How they agreed" openLabel="How they agreed" keepMounted>
                      <div className="flex flex-col gap-4 pt-3">
                        <Field id="method" label="How they agreed">
                          <Select id="method" name="method" defaultValue="manual">
                            <option value="manual">Told us (recorded by a person)</option>
                            <option value="form">Sign-up form</option>
                            <option value="double_opt_in">Confirmed by email</option>
                          </Select>
                        </Field>
                        <Field id="evidence" label="How we know">
                          <Input id="evidence" name="evidence" maxLength={300} placeholder="Newsletter box, fares page" />
                        </Field>
                        <Field id="notice_version" label="Notice they saw (needed to agree)">
                          <Input id="notice_version" name="notice_version" maxLength={60} placeholder="2026-12" />
                        </Field>
                      </div>
                    </Disclosure>
                    <label className="flex items-center gap-2 text-sm">
                      <input type="checkbox" name="demo" /> Sample contact, for trying the simulated email provider
                    </label>
                  </ActionForm>
                </div>
              </SheetContent>
            </Sheet>
            <Sheet place="import">
              <SheetTrigger asChild>
                <Button variant="secondary">Import a file</Button>
              </SheetTrigger>
              <SheetContent aria-describedby="import-about">
                <SheetHeader>
                  <SheetTitle>Import a CSV file</SheetTitle>
                  <SheetDescription id="import-about">
                    Up to 10,000 rows. An opt-in counts only with how they agreed and the notice they saw.
                  </SheetDescription>
                </SheetHeader>
                <div className="flex flex-col gap-4 px-5 pb-6">
                  <ActionForm action={importContacts.bind(null, org, brand)} submitLabel="Import" pendingLabel="Importing…">
                    <CsvFileField id="file" label="CSV file" />
                    <Field id="import-tags" label="Tags for everyone (optional)">
                      <Input id="import-tags" name="tags" maxLength={400} />
                    </Field>
                    <Field id="import-notice" label="Notice every row agreed to (optional)">
                      <Input id="import-notice" name="notice_version" maxLength={60} />
                    </Field>
                    <label className="flex items-center gap-2 text-sm">
                      <input type="checkbox" name="demo" /> Sample contacts, for trying the simulated email provider
                    </label>
                  </ActionForm>
                  <Disclosure label="Which columns?" openLabel="Hide columns">
                    <p className="pt-2 text-[0.8125rem] text-fg-muted">
                      email, phone, name, tags, email_opt_in_at, whatsapp_opt_in_at, consent_evidence, notice_version. A
                      file never removes an agreement or takes anyone off the do-not-contact list.
                    </p>
                  </Disclosure>
                </div>
              </SheetContent>
            </Sheet>
            {canExport && total > 0 ? (
              <Button asChild variant="secondary">
                <a href={listHref(base, filter, 1, "contacts/export")} download data-testid="contacts-export">
                  Download {isNarrowed ? "these" : "all"}
                </a>
              </Button>
            ) : null}
          </>
        }
      />

      <div role="region" aria-label="Summary" className="mb-4 grid grid-cols-2 gap-3 sm:flex sm:flex-wrap">
        <span className="sr-only" data-testid="contacts-summary">
          {`${people(summary.total)}, ${n(summary.reachable.email ?? 0)} can be emailed, ${n(summary.reachable.whatsapp ?? 0)} on WhatsApp`}
          {demo.total ? `; sample: ${demoLine}` : ""}
        </span>
        {stats.map((s) => (
          <Link key={s.label} href={listHref(base, { q: "", tag: "", reach: s.reach, page: 1, sample })} className="mos-glass-stat">
            <span className="glass-stat-label block">{s.label}</span>
            <span className="glass-stat-value block">{n(s.value)}</span>
          </Link>
        ))}
        {sample ? (
          <Link href={listHref(base, { q: "", tag: "", reach: "", page: 1 })} className="mos-glass-stat" data-testid="contacts-demo">
            <span className="glass-stat-label block">
              Showing sample contacts <Badge tone="warning">Demo data</Badge>
            </span>
            <span className="glass-stat-value block">{n(summary.total)}</span>
            <span className="block text-[0.75rem] text-fg-muted">Real contacts, not in the counts beside. Show them.</span>
          </Link>
        ) : demo.total ? (
          <Link href={listHref(base, { q: "", tag: "", reach: "", page: 1, sample: true })} className="mos-glass-stat" data-testid="contacts-demo">
            <span className="glass-stat-label block">
              Sample contacts <Badge tone="warning">Demo data</Badge>
            </span>
            <span className="glass-stat-value block">{n(demo.total)}</span>
            <span className="block text-[0.75rem] text-fg-muted">
              {n(demo.reachable.email ?? 0)} can be emailed, {n(demo.reachable.whatsapp ?? 0)} on WhatsApp. Not in the counts beside or the
              list below. Show them.
            </span>
          </Link>
        ) : null}
      </div>

      <Card className="mb-4 flex flex-col gap-4">
        <form className="flex flex-wrap items-center gap-2" method="get" role="search">
          {filter.reach ? <input type="hidden" name="reach" value={filter.reach} /> : null}
          {tag ? <input type="hidden" name="tag" value={tag} /> : null}
          {sample ? <input type="hidden" name="data" value="demo" /> : null}
          <label htmlFor="q" className="sr-only">
            Search
          </label>
          <Input
            id="q"
            name="q"
            type="search"
            defaultValue={q}
            placeholder="Search a name, email or phone"
            maxLength={320}
            className="min-w-0 flex-1 basis-60"
          />
          <Button type="submit" variant="secondary">
            Search
          </Button>
        </form>

        <div className="flex flex-wrap items-center gap-3">
          <nav aria-label="Who" className="mos-segmented">
            {REACH_CHOICES.map((c) =>
              c.value === filter.reach ? (
                <span key={c.value} aria-current="page">
                  {c.label}
                </span>
              ) : (
                <Link key={c.value} href={listHref(base, { ...filter, reach: c.value }, 1)}>
                  {c.label}
                </Link>
              ),
            )}
          </nav>
          {tags.length ? (
            <nav aria-label="Popular tags" className="flex flex-wrap gap-1.5">
              {tags.slice(0, 10).map(([t, count]) => (
                <Link
                  key={t}
                  href={listHref(base, { ...filter, tag: t === tag ? "" : t }, 1)}
                  aria-current={t === tag ? "page" : undefined}
                  title={`${people(count)}`}
                >
                  <Badge tone={t === tag ? "accent" : "neutral"}>
                    #{t} · {count}
                  </Badge>
                </Link>
              ))}
            </nav>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="font-medium" data-testid="contacts-matched">
            {isNarrowed ? `${people(total)} match` : people(total)}
            {sample ? " (sample)" : ""}
          </span>
          {isNarrowed ? (
            <Link className="text-accent hover:underline" href={listHref(base, { q: "", tag: "", reach: "", page: 1, sample })}>
              Clear
            </Link>
          ) : null}
        </div>

        {contacts.length === 0 ? (
          <EmptyState title={page > 1 ? "No more contacts" : isNarrowed ? "No contacts match" : "No contacts yet"}>
            {page > 1 && pages.newer !== null ? (
              <Link className="text-accent hover:underline" href={listHref(base, filter, pages.newer)}>
                Newer contacts
              </Link>
            ) : isNarrowed ? (
              "Try part of the name, or fewer filters."
            ) : (
              "Add someone, or import a file."
            )}
          </EmptyState>
        ) : (
          <div className="flex flex-col gap-3">
            <ul className="divide-y divide-border" data-testid="contacts">
              {contacts.map((c) => {
                const phone = c.phone ? formatPhone(c.phone) : null;
                const label = c.name || c.email || phone || "Contact";
                const sub = c.name ? c.email || phone : c.email && phone ? phone : null;
                const unreachable = unreachableBadge(c.channels);
                return (
                  <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5 sm:flex-nowrap">
                    {/* The padding makes a bigger tap area on phones; the negative margin keeps the row's layout. */}
                    <label className="-m-3 flex shrink-0 cursor-pointer items-center p-3 sm:m-0 sm:p-0">
                      <input type="checkbox" name="ids" form={BULK} value={c.id} aria-label={`Choose ${label}`} className="shrink-0" />
                    </label>
                    <span className="min-w-0 flex-1">
                      <Link className="block truncate font-medium hover:underline" href={`${base}/contacts/${c.id}`}>
                        {label}
                      </Link>
                      {sub ? <span className="block truncate text-[0.8125rem] text-fg-muted">{sub}</span> : null}
                    </span>
                    <span className="hidden flex-wrap justify-end gap-1 md:flex">
                      {c.tags.slice(0, 3).map((t) => (
                        <Badge key={t}>#{t}</Badge>
                      ))}
                      {c.tags.length > 3 ? <Badge>+{c.tags.length - 3}</Badge> : null}
                    </span>
                    <span className="flex shrink-0 basis-full flex-wrap gap-1 pl-7 sm:basis-auto sm:flex-nowrap sm:pl-0">
                      {c.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                      {c.channels.email?.reachable ? <Badge tone="success">Email</Badge> : null}
                      {c.channels.whatsapp?.reachable ? <Badge tone="success">WhatsApp</Badge> : null}
                      {!c.channels.email?.reachable && !c.channels.whatsapp?.reachable ? (
                        <Badge tone={unreachable.tone}>{unreachable.label}</Badge>
                      ) : null}
                    </span>
                    <span className="hidden w-24 shrink-0 text-right text-[0.8125rem] text-fg-muted sm:block">{when(c.created_at)}</span>
                  </li>
                );
              })}
            </ul>
            {pages.line || pages.newer !== null || pages.older !== null ? (
              <nav aria-label="More contacts" className="flex flex-wrap items-center gap-4 text-sm" data-testid="contacts-pages">
                {pages.line ? <span className="text-fg-muted">{pages.line}</span> : null}
                {pages.newer !== null ? (
                  <Link className="text-accent hover:underline" href={listHref(base, filter, pages.newer)}>
                    Newer contacts
                  </Link>
                ) : null}
                {pages.older !== null ? (
                  <Link className="text-accent hover:underline" href={listHref(base, filter, pages.older)}>
                    Older contacts
                  </Link>
                ) : null}
              </nav>
            ) : null}
            {/* The ticks above join this form by its id. Once one is ticked the bar floats at the
                bottom of the screen with the count, so a phone need not scroll past every row. */}
            <TickedBar form={BULK} name="ids" one="contact" many="contacts" go="Tag them">
              <ActionForm
                id={BULK}
                action={retagContacts.bind(null, org, brand)}
                submitLabel="Apply"
                variant="secondary"
                className="flex flex-col gap-3"
              >
                <input type="hidden" name="q" value={q} />
                <input type="hidden" name="tag" value={tag} />
                <input type="hidden" name="reach" value={filter.reach} />
                <input type="hidden" name="data" value={sample ? "demo" : ""} />
                <fieldset className="flex flex-wrap items-end gap-3" aria-label="Tag several at once">
                  <Field id="bulk-op" label="Change">
                    <Select id="bulk-op" name="op" defaultValue="add">
                      <option value="add">Add</option>
                      <option value="remove">Remove</option>
                    </Select>
                  </Field>
                  <Field id="bulk-tags" label="Tag names">
                    <Input id="bulk-tags" name="tags" maxLength={400} placeholder="vip, monsoon" />
                  </Field>
                  <Field id="bulk-scope" label="On">
                    <Select id="bulk-scope" name="scope" defaultValue="ticked">
                      <option value="ticked">The ones I ticked</option>
                      <option value="all">{everyoneLabel(total, isNarrowed)}</option>
                    </Select>
                  </Field>
                </fieldset>
              </ActionForm>
            </TickedBar>
          </div>
        )}
      </Card>

      <Card role="region" className="flex flex-col gap-3" aria-labelledby="suppressions">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="suppressions" className="font-medium">
            Do-not-contact list
          </h2>
          <span className="text-[0.8125rem] text-fg-muted">
            {suppressions.length
              ? `${n(suppressions.length)}${suppressions.length === 50 ? "+" : ""} ${suppressions.length === 1 ? "address" : "addresses"}`
              : "Empty"}
          </span>
        </div>
        {lifted ? <InlineAlert tone="success" title={lifted} /> : null}
        {suppressions.length ? (
          <ul className="divide-y divide-border text-sm" data-testid="suppressions">
            {suppressions.map((s) => {
              const row = suppressionRow(s);
              return (
                <li key={s.id} className="flex flex-wrap items-center gap-3 py-2">
                  <Badge tone="danger">{row.label}</Badge>
                  {row.demo ? <Badge tone="warning">Demo data</Badge> : null}
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{row.address}</span>
                    {row.note ? <span className="block break-words text-[0.8125rem] text-fg-muted">Why: {row.note}</span> : null}
                  </span>
                  <span className="text-[0.8125rem] text-fg-muted">
                    {s.channel === "email" ? "Email" : "WhatsApp"} · {when(s.created_at)}
                  </span>
                  {LIFTABLE.has(s.reason) ? (
                    <div className="basis-full">
                      <Disclosure label="Take off the list" openLabel="Keep on the list">
                        <div className="pt-3">
                          <ActionForm
                            action={liftSuppression.bind(null, org, brand, s.id, s.channel)}
                            submitLabel="Take off the list"
                            variant="secondary"
                            className="flex flex-wrap items-end gap-3"
                          >
                            <Field
                              id={`lift-${s.id}`}
                              label="What shows they want to hear from you"
                              hint="For example: wrote on WhatsApp on 23 Dec that STOP was a mistake. Kept with the entry."
                            >
                              <Input id={`lift-${s.id}`} name="note" required minLength={10} maxLength={500} />
                            </Field>
                          </ActionForm>
                        </div>
                      </Disclosure>
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        ) : null}
        <Disclosure label="Add an address" openLabel="Hide">
          <div className="pt-3">
            <ActionForm
              action={suppressAddress.bind(null, org, brand)}
              submitLabel="Add to the list"
              variant="secondary"
              resetOnSuccess
              className="flex flex-wrap items-end gap-3"
            >
              <Field id="suppress-channel" label="Channel">
                <Select id="suppress-channel" name="channel" defaultValue="email">
                  <option value="email">Email</option>
                  <option value="whatsapp">WhatsApp</option>
                </Select>
              </Field>
              <Field id="suppress-address" label="Address">
                <Input id="suppress-address" name="address" required maxLength={320} />
              </Field>
              <Field id="suppress-note" label="Why">
                <Input id="suppress-note" name="note" required maxLength={180} placeholder="Asked us by phone to stop" />
              </Field>
            </ActionForm>
          </div>
        </Disclosure>
      </Card>
    </>
  );
}

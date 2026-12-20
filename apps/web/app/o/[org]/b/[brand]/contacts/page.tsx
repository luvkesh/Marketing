import { Badge, Button, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import {
  apiFilter,
  CONTACT_ROLES,
  CONTACTS_PER_PAGE,
  EXPORT_ROLES,
  filterOf,
  listHref,
  narrowed,
  pageLine,
  REACH_CHOICES,
  reach,
  summaryLine,
  suppressionLabel,
} from "@/lib/contacts";
import { dateOnly } from "@/lib/when";

import { addContact, importContacts, retagContacts, suppressAddress } from "./actions";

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
  }>;
}) {
  const { org, brand } = await params;
  const filter = filterOf(await searchParams);
  const { q, tag, page } = filter;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(listHref(base, filter, page));
  const me = await client.GET("/api/v1/me").then(data);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  // People's details: the page is not listed for other roles, and the API refuses them.
  if (!CONTACT_ROLES.includes(role)) notFound();
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateOnly(iso, zone);
  const path = { org_id: org, brand_id: brand };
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
  const tags = Object.entries(summary.tags);
  const total = matched.count;
  const pages = pageLine(total, page, contacts.length);
  const people = (n: number) => `${n.toLocaleString("en-IN")} ${n === 1 ? "contact" : "contacts"}`;
  const canExport = EXPORT_ROLES.includes(role);
  return (
    <>
      <PageHeader
        title="Contacts"
        description="The people you may email or message. Nobody is contacted without a recorded agreement, and a request to stop is honoured by every brand, for good."
      />
      <Card className="mb-4 flex flex-wrap items-center gap-3">
        <span className="font-medium" data-testid="contacts-summary">
          {summaryLine(summary.total, summary.reachable)}
        </span>
        {tags.length ? (
          <span className="flex flex-wrap gap-2 text-[13px]">
            {tags.slice(0, 12).map(([t, n]) => (
              <Link key={t} className="text-accent hover:underline" href={listHref(base, { q: "", tag: t, reach: "", page: 1 })}>
                {t} ({n})
              </Link>
            ))}
          </span>
        ) : null}
      </Card>

      <Card className="mb-4 flex flex-col gap-3">
        <form className="flex flex-wrap items-end gap-3" method="get" role="search">
          <Field id="q" label="Search" hint="Part of a name or email, or four or more digits of a phone number.">
            <Input id="q" name="q" type="search" defaultValue={q} placeholder="asha, @gmail.com, 98765" maxLength={320} />
          </Field>
          <Field id="tag" label="Tag">
            <Input id="tag" name="tag" defaultValue={tag} maxLength={40} />
          </Field>
          <Field id="reach" label="Who">
            <Select id="reach" name="reach" defaultValue={filter.reach}>
              {REACH_CHOICES.map((c) => (
                <option key={c.value} value={c.value}>
                  {c.label}
                </option>
              ))}
            </Select>
          </Field>
          <Button type="submit" variant="secondary">
            Show
          </Button>
          {narrowed(filter) ? (
            <Link className="text-sm underline" href={`${base}/contacts`}>
              Show everyone
            </Link>
          ) : null}
        </form>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span className="text-fg-muted" data-testid="contacts-matched">
            {narrowed(filter) ? `${people(total)} match` : people(total)}
          </span>
          {canExport && total > 0 ? (
            <a
              className="text-accent hover:underline"
              href={listHref(base, filter, 1, "contacts/export")}
              download
              data-testid="contacts-export"
            >
              Download {narrowed(filter) ? "these" : "all"} as a spreadsheet (CSV)
            </a>
          ) : null}
        </div>
        {contacts.length === 0 ? (
          <EmptyState title={page > 1 ? "No more contacts" : narrowed(filter) ? "No contacts match" : "No contacts yet"}>
            {narrowed(filter)
              ? "Try part of the name, or fewer filters."
              : "Add people below, or import a CSV file with how each agreed to hear from you."}
          </EmptyState>
        ) : (
          <ActionForm
            action={retagContacts.bind(null, org, brand)}
            submitLabel="Change tags"
            variant="secondary"
            className="flex flex-col gap-3"
          >
            <input type="hidden" name="q" value={q} />
            <input type="hidden" name="tag" value={tag} />
            <input type="hidden" name="reach" value={filter.reach} />
            <div className="overflow-x-auto">
              <table className="w-full text-sm" data-testid="contacts">
                <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                  <tr>
                    <th className="w-8 px-3 py-2 font-medium">
                      <span className="sr-only">Choose</span>
                    </th>
                    <th className="px-3 py-2 font-medium">Contact</th>
                    <th className="px-3 py-2 font-medium">Email</th>
                    <th className="px-3 py-2 font-medium">WhatsApp</th>
                    <th className="px-3 py-2 font-medium">Tags</th>
                    <th className="px-3 py-2 font-medium">Added</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {contacts.map((c) => {
                    const email = reach(c.channels.email);
                    const whatsapp = reach(c.channels.whatsapp);
                    const label = c.name || c.email || c.phone || "Contact";
                    return (
                      <tr key={c.id}>
                        <td className="px-3 py-2">
                          <input type="checkbox" name="ids" value={c.id} aria-label={`Choose ${label}`} />
                        </td>
                        <td className="px-3 py-2">
                          <Link className="font-medium text-accent hover:underline" href={`${base}/contacts/${c.id}`}>
                            {label}
                          </Link>
                          {c.name && c.email ? <div className="text-[13px] text-fg-muted">{c.email}</div> : null}
                          {c.name && !c.email && c.phone ? <div className="text-[13px] text-fg-muted">{c.phone}</div> : null}
                          {c.data_realm === "demo" ? (
                            <span className="ml-2">
                              <Badge tone="warning">Demo data</Badge>
                            </span>
                          ) : null}
                        </td>
                        <td className="px-3 py-2">
                          <Badge tone={email.tone}>{email.label}</Badge>
                        </td>
                        <td className="px-3 py-2">
                          <Badge tone={whatsapp.tone}>{whatsapp.label}</Badge>
                        </td>
                        <td className="px-3 py-2 text-[13px]">{c.tags.join(", ")}</td>
                        <td className="px-3 py-2 text-[13px] text-fg-muted">{when(c.created_at)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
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
            <fieldset className="flex flex-col gap-3 border-t border-border pt-3" aria-labelledby="bulk-tags">
              <legend id="bulk-tags" className="font-medium">
                Tag several at once
              </legend>
              <div className="flex flex-wrap gap-4 text-sm">
                <label className="flex items-center gap-2">
                  <input type="radio" name="scope" value="ticked" defaultChecked /> The ones I ticked
                </label>
                <label className="flex items-center gap-2">
                  <input type="radio" name="scope" value="all" /> All {people(total)}{" "}
                  {narrowed(filter) ? "that match" : "of this brand"}
                </label>
              </div>
              <div className="flex flex-wrap items-end gap-3">
                <Field id="add-tags" label="Add tags" hint="Comma separated, for example monsoon, vip.">
                  <Input id="add-tags" name="add" maxLength={400} />
                </Field>
                <Field id="remove-tags" label="Remove tags">
                  <Input id="remove-tags" name="remove" maxLength={400} />
                </Field>
              </div>
            </fieldset>
          </ActionForm>
        )}
      </Card>

      <div className="mb-4 grid gap-4 lg:grid-cols-2">
        <Card role="region" className="flex flex-col gap-3" aria-labelledby="add-contact">
          <h2 id="add-contact" className="font-medium">
            Add a contact
          </h2>
          <ActionForm action={addContact.bind(null, org, brand)} submitLabel="Add contact">
            <Field id="email" label="Email">
              <Input id="email" name="email" type="email" maxLength={320} />
            </Field>
            <Field id="phone" label="Phone (optional)" hint="Without a country code it is taken as Indian (+91).">
              <Input id="phone" name="phone" maxLength={40} />
            </Field>
            <Field id="name" label="Name (optional)">
              <Input id="name" name="name" maxLength={120} />
            </Field>
            <Field id="tags" label="Tags (optional)" hint="Comma separated, for example monsoon, delhi.">
              <Input id="tags" name="tags" maxLength={400} />
            </Field>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="email_opt_in" /> Agreed to marketing email
            </label>
            <Field id="method" label="How they agreed">
              <Select id="method" name="method" defaultValue="form">
                <option value="form">Sign-up form</option>
                <option value="double_opt_in">Confirmed by email</option>
                <option value="manual">Told us (recorded by a person)</option>
              </Select>
            </Field>
            <Field id="evidence" label="How we know" hint="For example: newsletter box on the fares page, 12 Dec 2026.">
              <Input id="evidence" name="evidence" maxLength={300} />
            </Field>
            <Field id="notice_version" label="Notice they saw" hint="The version of the privacy notice, for example 2026-12.">
              <Input id="notice_version" name="notice_version" maxLength={60} />
            </Field>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="demo" /> Sample contact, for trying the simulated email provider
            </label>
          </ActionForm>
        </Card>

        <Card role="region" className="flex flex-col gap-3" aria-labelledby="import-contacts">
          <h2 id="import-contacts" className="font-medium">
            Import a CSV file
          </h2>
          <p className="text-[13px] text-fg-muted">
            Columns: email, phone, name, tags, email_opt_in_at, whatsapp_opt_in_at, consent_evidence, notice_version. An
            opt-in counts only with its evidence and a notice version; rows without them are imported but not reachable.
            A file never removes an agreement or takes anyone off the do-not-contact list. Up to 2 MB and 10,000 rows.
          </p>
          <ActionForm action={importContacts.bind(null, org, brand)} submitLabel="Import" pendingLabel="Importing…">
            <Field id="file" label="CSV file">
              <Input id="file" name="file" type="file" accept=".csv,text/csv" />
            </Field>
            <Field id="import-tags" label="Tags for everyone in the file (optional)">
              <Input id="import-tags" name="tags" maxLength={400} />
            </Field>
            <Field id="import-notice" label="Notice every row agreed to (optional)" hint="Unless a row's own column says otherwise.">
              <Input id="import-notice" name="notice_version" maxLength={60} />
            </Field>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" name="demo" /> Sample contacts, for trying the simulated email provider
            </label>
          </ActionForm>
        </Card>
      </div>

      <Card role="region" className="flex flex-col gap-3" aria-labelledby="suppressions">
        <h2 id="suppressions" className="font-medium">
          Do-not-contact list
        </h2>
        <p className="text-[13px] text-fg-muted">
          Addresses no brand of the organization ever sends marketing to: people who unsubscribed, addresses that no longer
          work, spam complaints and the ones people add. Only a scrambled copy of each address is kept, and nothing takes one
          off the list.
        </p>
        {suppressions.length === 0 ? (
          <p className="text-sm">Nobody on the list yet.</p>
        ) : (
          <ul className="divide-y divide-border text-sm" data-testid="suppressions">
            {suppressions.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-3 py-2">
                <Badge tone="danger">{suppressionLabel(s.reason)}</Badge>
                <span>{s.contact ? s.contact.email || s.contact.phone : "An address no contact of this brand has"}</span>
                <span className="text-[13px] text-fg-muted">
                  {s.channel === "email" ? "Email" : "WhatsApp"} · {when(s.created_at)} · {s.source}
                </span>
              </li>
            ))}
          </ul>
        )}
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
      </Card>
    </>
  );
}

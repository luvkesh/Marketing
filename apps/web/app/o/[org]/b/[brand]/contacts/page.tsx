import { Badge, Button, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { brandTimeZone } from "@/lib/brand-time";
import { api, data } from "@/lib/api";
import { defaultCallingCode } from "@/lib/preferences-server";
import { dateOnly } from "@/lib/when";
import { CONTACT_ROLES, CONTACTS_PER_PAGE, pageOf, pageOfList, reach, summaryLine, suppressionLabel } from "@/lib/contacts";

import { addContact, importContacts, suppressAddress } from "./actions";

const first = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";

/** The brand's contacts, their consent and the organization's suppression list (6.5.1, 6.5.2). */
export default async function Contacts({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ tag?: string | string[]; q?: string | string[]; page?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateOnly(iso, zone);
  const query = await searchParams;
  const tag = first(query.tag).trim().toLowerCase();
  const q = first(query.q).trim();
  const page = pageOf(query.page);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/contacts`);
  const me = await client.GET("/api/v1/me").then(data);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  // People's details: the page is not listed for other roles, and the API refuses them.
  if (!CONTACT_ROLES.includes(role)) notFound();
  const path = { org_id: org, brand_id: brand };
  const calling = await defaultCallingCode(client, org);
  const [summary, rows, suppressions] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/summary", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts", {
        params: {
          path,
          // One more than a page shows, so the page knows whether older contacts follow.
          query: {
            limit: CONTACTS_PER_PAGE + 1,
            offset: (page - 1) * CONTACTS_PER_PAGE,
            ...(tag ? { tag } : {}),
            ...(q ? { q } : {}),
          },
        },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/suppressions", { params: { path, query: { limit: 50 } } }).then(data),
  ]);
  const tags = Object.entries(summary.tags);
  // The summary counts everyone, so it is the list's total only when nothing narrows it.
  const { shown: contacts, line, newer, older } = pageOfList(rows, page, tag || q ? null : summary.total);
  const pageHref = (n: number) => {
    const search = new URLSearchParams();
    if (tag) search.set("tag", tag);
    if (n > 1) search.set("page", String(n));
    const s = search.toString();
    return `${base}/contacts${s ? `?${s}` : ""}`;
  };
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
              <Link key={t} className="text-accent hover:underline" href={`${base}/contacts?tag=${encodeURIComponent(t)}`}>
                {t} ({n})
              </Link>
            ))}
          </span>
        ) : null}
      </Card>

      <Card className="mb-4 flex flex-col gap-3">
        <form className="flex flex-wrap items-end gap-3" method="get">
          <Field id="q" label="Find an address">
            <Input id="q" name="q" defaultValue={q} placeholder={`name@example.com or +${calling}…`} maxLength={320} />
          </Field>
          <Field id="tag" label="Tag">
            <Input id="tag" name="tag" defaultValue={tag} maxLength={40} />
          </Field>
          <Button type="submit" variant="secondary">
            Show
          </Button>
          {tag || q ? (
            <Link className="text-sm underline" href={`${base}/contacts`}>
              Show everyone
            </Link>
          ) : null}
        </form>
        {contacts.length === 0 ? (
          <EmptyState title={page > 1 ? "No more contacts" : tag || q ? "No contacts match" : "No contacts yet"}>
            Add people below, or import a CSV file with how each agreed to hear from you.
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="contacts">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Contact</th>
                  <th className="px-3 py-2 font-medium">Email</th>
                  <th className="px-3 py-2 font-medium">Tags</th>
                  <th className="px-3 py-2 font-medium">Added</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {contacts.map((c) => {
                  const email = reach(c.channels.email);
                  return (
                    <tr key={c.id}>
                      <td className="px-3 py-2">
                        <Link className="font-medium text-accent hover:underline" href={`${base}/contacts/${c.id}`}>
                          {c.name || c.email || c.phone}
                        </Link>
                        {c.name && c.email ? <div className="text-[13px] text-fg-muted">{c.email}</div> : null}
                        {c.data_realm === "demo" ? (
                          <span className="ml-2">
                            <Badge tone="warning">Demo data</Badge>
                          </span>
                        ) : null}
                      </td>
                      <td className="px-3 py-2">
                        <Badge tone={email.tone}>{email.label}</Badge>
                      </td>
                      <td className="px-3 py-2 text-[13px]">{c.tags.join(", ")}</td>
                      <td className="px-3 py-2 text-[13px] text-fg-muted">{when(c.created_at)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {line ? (
          <nav aria-label="More contacts" className="flex flex-wrap items-center gap-4 text-sm" data-testid="contacts-pages">
            <span className="text-fg-muted">{line}</span>
            {newer !== null ? (
              <Link className="text-accent hover:underline" href={pageHref(newer)}>
                Newer contacts
              </Link>
            ) : null}
            {older !== null ? (
              <Link className="text-accent hover:underline" href={pageHref(older)}>
                Older contacts
              </Link>
            ) : null}
          </nav>
        ) : null}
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
            <Field id="phone" label="Phone (optional)" hint={`Without a country code it gets +${calling}, your business's country. Change the country in Preferences.`}>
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

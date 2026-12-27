import { Badge, Card, Field, Input, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { FORMAT_KIND, holdsPage, slugOf } from "@/lib/content-pages";
import { CHANGE_STATUS, type Site, type SiteChange } from "@/lib/sites";

import { draftPageFromContent } from "../website/actions";

const when = (iso: string, timeZone: string) =>
  new Date(iso).toLocaleString("en-IN", { timeZone, dateStyle: "medium", timeStyle: "short" });

/**
 * Approved website content on the brand's site (backlog 6.4.1): the pages drafted from it,
 * and a form to draft it as a new page. The draft is then checked, decided by someone who
 * did not write it and published from the Website page, as any change.
 */
export function SitePagePanel({
  org,
  brand,
  adaptation,
  changes,
  sites,
  canWrite,
  timeZone,
}: {
  org: string;
  brand: string;
  adaptation: { id: string; status: string; format: string; copy: Record<string, unknown> };
  changes: SiteChange[];
  sites: Site[];
  canWrite: boolean;
  timeZone: string;
}) {
  const website = `/o/${org}/b/${brand}/website`;
  const usable = sites.filter((s) => s.status === "active" && s.mode === "cms" && s.cms);
  const held = changes.find(holdsPage);
  const title = typeof adaptation.copy["title"] === "string" ? adaptation.copy["title"] : "";
  const suggested = slugOf(title);
  const kind = FORMAT_KIND[adaptation.format] ?? "page";
  const name = (id: string) => sites.find((s) => s.id === id)?.name ?? "the site";
  return (
    <Card role="region" aria-labelledby="site-page" className="flex flex-col gap-3">
      <h2 id="site-page" className="font-medium">
        On the website
      </h2>
      {changes.length ? (
        <ul className="flex flex-col gap-2 text-[0.8125rem]" data-testid="content-pages">
          {changes.map((c) => {
            const s = CHANGE_STATUS[c.status];
            return (
              <li key={c.id} className="flex flex-col gap-0.5">
                <span className="flex flex-wrap items-center gap-2">
                  <Link className="text-accent hover:underline" href={`${website}/${c.site_id}/changes/${c.id}`}>
                    {c.path}
                  </Link>
                  <Badge tone={s.tone}>{s.label}</Badge>
                  <span className="text-fg-muted">on {name(c.site_id)}</span>
                </span>
                {c.status === "published" && c.url && c.verified_at ? (
                  <span className="text-fg-muted">
                    Verified live at{" "}
                    <a className="break-all text-accent hover:underline" href={c.url} rel="noreferrer" target="_blank">
                      {c.url}
                    </a>{" "}
                    on {when(c.verified_at, timeZone)}.
                  </span>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-[0.8125rem] text-fg-muted">Not drafted as a page yet.</p>
      )}
      {adaptation.status !== "approved" ? (
        <p className="text-[0.8125rem] text-fg-muted">Once approved, it can be drafted as a new page of the brand&apos;s site.</p>
      ) : held ? (
        <p className="text-[0.8125rem] text-fg-muted">
          It has its page; drafting it at another address waits until that change is rejected, fails or is rolled back.
        </p>
      ) : !canWrite ? null : usable.length === 0 ? (
        <p className="text-[0.8125rem] text-fg-muted">
          Add the brand&apos;s site with its CMS account under{" "}
          <Link className="text-accent hover:underline" href={website}>
            Website
          </Link>{" "}
          to draft this as a page.
        </p>
      ) : (
        <ActionForm action={draftPageFromContent.bind(null, org, brand, adaptation.id)} submitLabel="Draft as a new page">
          <p className="text-[0.8125rem] text-fg-muted">
            The title, the text and the description become the page&apos;s. The draft changes nothing on the site: its
            checks run when it is sent for review, someone who did not write it approves it, and it goes live only
            after your controls check it.
          </p>
          <Field id="site_id" label="Site">
            <Select id="site_id" name="site_id" defaultValue={usable[0]?.id}>
              {usable.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.domain})
                </option>
              ))}
            </Select>
          </Field>
          <Field id="page_kind" label="Kind of page" hint={`A ${adaptation.format === "blog_post" ? "blog post" : "landing page"} is a ${kind} unless you choose.`}>
            <Select id="page_kind" name="page_kind" defaultValue="">
              <option value="">As the format suggests ({kind})</option>
              <option value={kind === "post" ? "page" : "post"}>{kind === "post" ? "page" : "post"}</option>
            </Select>
          </Field>
          <Field id="slug" label="Page address (optional)" hint={suggested ? `Made from the title: ${suggested}` : "The title has no letters an address can use: write one."}>
            <Input id="slug" name="slug" maxLength={100} pattern="[a-z0-9]+(-[a-z0-9]+)*" required={!suggested} />
          </Field>
        </ActionForm>
      )}
    </Card>
  );
}

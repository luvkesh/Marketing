import { Badge, Card, Disclosure } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { platformLabel } from "@/lib/integrations";
import { type SitePageAccounts, offered, trackedText } from "@/lib/page-numbers";
import { can, type Rights } from "@/lib/roles";

import { setPageAccounts } from "../actions";

/**
 * The Google search data (Search Console) and website visits data (Analytics) accounts that
 * read the site's pages (backlog 6.3.2). Data managers choose them; a change's page is read
 * by them once it is live.
 */
export function PageAccounts({
  org,
  brand,
  siteId,
  found,
  unreadable = [],
  rights,
  active,
}: {
  org: string;
  brand: string;
  siteId: string;
  found: SitePageAccounts;
  /** The brand's page numbers accounts that cannot read this site, with why. */
  unreadable?: { id: string; display_name: string; platform: string; reason: string }[];
  rights: Rights;
  active: boolean;
}) {
  const canChoose = can(rights, "data.manage") && active;
  const options = offered(found);
  return (
    <Card className="mb-4 flex flex-col gap-3" role="region" aria-labelledby="page-accounts-title">
      <h2 id="page-accounts-title" className="font-medium">
        Page numbers
      </h2>
      <p className="text-[0.8125rem] text-fg-muted">
        Accounts for <GlossaryTerm id="search_console">Google search data</GlossaryTerm> and{" "}
        <GlossaryTerm id="ga4">website visits data</GlossaryTerm> that read this site&apos;s pages one by one, so a
        changed page can be compared before and after.
      </p>
      <Disclosure label="How page numbers work" openLabel="Hide how page numbers work">
        <p className="text-[0.8125rem] text-fg-muted">
          Once a change is live, its page is read by these accounts and the {28} days before it are asked for. The two
          periods are the same length, and the day it went live is left out.
        </p>
      </Disclosure>
      {found.accounts.length === 0 ? (
        <p className="text-[0.8125rem]">No account reads this site&apos;s pages yet.</p>
      ) : (
        <ul className="flex flex-col gap-1 text-[0.8125rem]" data-testid="page-accounts">
          {found.accounts.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-2" data-testid="page-account">
              <span className="font-medium">{a.display_name}</span>
              <span className="text-fg-muted">{platformLabel(a.platform)}</span>
              {a.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
              <span className="text-fg-muted">{trackedText(a)}</span>
            </li>
          ))}
        </ul>
      )}
      {unreadable.length > 0 ? (
        <ul className="flex flex-col gap-1 text-[0.8125rem] text-fg-muted" data-testid="page-accounts-unreadable">
          {unreadable.map((a) => (
            <li key={a.id}>
              <span className="font-medium">{`${a.display_name} (${platformLabel(a.platform)})`}</span> cannot read this
              site: {a.reason}
            </li>
          ))}
        </ul>
      ) : null}
      {canChoose ? (
        options.length === 0 ? (
          unreadable.length > 0 ? null : (
            <p className="text-[0.8125rem] text-fg-muted">
              Connect a Google Search Console or Google Analytics account under{" "}
              <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/integrations`}>
                Connected accounts
              </Link>{" "}
              first.
            </p>
          )
        ) : (
          <ActionForm
            action={setPageAccounts.bind(null, org, brand, siteId)}
            submitLabel="Save accounts"
            className="flex flex-col gap-2"
          >
            <fieldset className="flex flex-col gap-1 text-[0.8125rem]">
              <legend className="mb-1 font-medium">Accounts that read this site&apos;s pages</legend>
              {options.map(({ account, linked }) => (
                <label key={account.id} className="flex items-center gap-2">
                  <input type="checkbox" name="account_ids" value={account.id} defaultChecked={linked} />
                  {`${account.display_name} (${platformLabel(account.platform)})`}
                </label>
              ))}
            </fieldset>
          </ActionForm>
        )
      ) : null}
    </Card>
  );
}

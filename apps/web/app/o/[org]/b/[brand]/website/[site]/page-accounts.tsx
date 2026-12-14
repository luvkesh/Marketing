import { Badge, Card } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { platformLabel } from "@/lib/integrations";
import { DATA_ROLES, type SitePageAccounts, offered, trackedText } from "@/lib/page-numbers";

import { setPageAccounts } from "../actions";

/**
 * The Search Console and Analytics accounts that read the site's pages (backlog 6.3.2).
 * Data managers choose them; a change's page is read by them once it is live.
 */
export function PageAccounts({
  org,
  brand,
  siteId,
  found,
  role,
  active,
}: {
  org: string;
  brand: string;
  siteId: string;
  found: SitePageAccounts;
  role: string;
  active: boolean;
}) {
  const canChoose = DATA_ROLES.includes(role) && active;
  const options = offered(found);
  return (
    <Card className="mb-4 flex flex-col gap-3" role="region" aria-labelledby="page-accounts-title">
      <h2 id="page-accounts-title" className="font-medium">
        Page numbers
      </h2>
      <p className="text-[13px] text-fg-muted">
        Search Console and Analytics accounts that read single pages of this site. Once a change is live, its page is
        read by them and the {28} days before it are asked for, so the page can be compared before and after.
      </p>
      {found.accounts.length === 0 ? (
        <p className="text-[13px]">No account reads this site&apos;s pages yet.</p>
      ) : (
        <ul className="flex flex-col gap-1 text-[13px]" data-testid="page-accounts">
          {found.accounts.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-2" data-testid="page-account">
              <span className="font-medium">{a.display_name}</span>
              <span className="text-fg-muted">{platformLabel(a.platform)}</span>
              {a.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
              <span className="text-fg-muted">{trackedText(a)}</span>
            </li>
          ))}
        </ul>
      )}
      {canChoose ? (
        options.length === 0 ? (
          <p className="text-[13px] text-fg-muted">
            Connect a Search Console or Analytics account in{" "}
            <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/integrations`}>
              Integrations
            </Link>{" "}
            first.
          </p>
        ) : (
          <ActionForm
            action={setPageAccounts.bind(null, org, brand, siteId)}
            submitLabel="Save accounts"
            className="flex flex-col gap-2"
          >
            <fieldset className="flex flex-col gap-1 text-[13px]">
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

import { SITE_NAME } from "@/lib/site";
import { siteAddress } from "@/lib/site-address";
import { Badge, Card, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { platformLabel } from "@/lib/integrations";
import { editorAccounts } from "@/lib/sites";
import { can, rightsIn } from "@/lib/roles";

import { addSite } from "./actions";

/** The brand's websites (backlog 6.1): each changed through its CMS account, or by a person. */
export default async function Website({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/website`);
  const path = { org_id: org, brand_id: brand };
  const [me, sites, accounts, connectors] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/integrations", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/connectors", { params: { path: { org_id: org } } }).then(data),
  ]);
  const rights = rightsIn(me, org);
  const taken = new Set(sites.filter((s) => s.status === "active").map((s) => s.integration_account_id));
  const cms = editorAccounts(accounts, connectors).filter((a) => !taken.has(a.id));
  return (
    <>
      <PageHeader
        title="Website"
        description="Your websites. Every change is drafted, checked and approved by someone who did not write it before it goes live. Checkout, cart, account and legal pages, theme code and areas you protect are never touched."
      />
      {sites.length === 0 ? (
        <Card className="mb-4">
          <EmptyState title="No sites yet">
            Add your site here. For now a person makes its changes: {SITE_NAME} is still finishing its links with the
            tools websites are edited in, such as WordPress.
          </EmptyState>
        </Card>
      ) : (
        <ul className="mb-4 flex flex-col gap-3" data-testid="sites">
          {sites.map((s) => (
            <li key={s.id}>
              <Card className="flex flex-wrap items-center gap-3">
                <Link className="font-medium text-accent hover:underline" href={`${base}/website/${s.id}`}>
                  {s.name}
                </Link>
                <span className="text-[0.8125rem] text-fg-muted">{siteAddress(s.base_url)}</span>
                <Badge tone={s.mode === "cms" ? "accent" : "neutral"}>
                  {s.mode === "cms" ? `Through ${s.cms?.name ?? platformLabel(s.platform ?? "")}` : "Changed by a person"}
                </Badge>
                {s.status === "archived" ? <Badge tone="neutral">Archived</Badge> : null}
                {s.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
              </Card>
            </li>
          ))}
        </ul>
      )}
      {can(rights, "integrations.manage") ? (
        <Card className="flex flex-col gap-3">
          <h2 className="font-medium">Add a site</h2>
          <ActionForm action={addSite.bind(null, org, brand)} submitLabel="Add site">
            <Field id="name" label="Name">
              <Input id="name" name="name" required maxLength={100} placeholder="Main site" />
            </Field>
            <Field
              id="integration_account_id"
              label="Website editor account"
              hint="The account in the tool your site is edited in (its CMS, such as WordPress). The site's address is the one it reports."
            >
              <Select id="integration_account_id" name="integration_account_id" defaultValue={cms[0]?.id ?? ""}>
                {cms.map((a) => (
                  <option key={a.id} value={a.id}>
                    {platformLabel(a.platform)}: {a.display_name}
                  </option>
                ))}
                <option value="">None: a person changes it</option>
              </Select>
            </Field>
            <Field id="base_url" label="Address (only without an editor account)" hint="The site's own address over HTTPS, without a page, for example https://www.example.com.">
              <Input id="base_url" name="base_url" maxLength={300} />
            </Field>
          </ActionForm>
        </Card>
      ) : null}
    </>
  );
}

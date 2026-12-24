import { Field, InlineAlert, Input } from "@mos/ui";
import type { Metadata } from "next";
import { cookies } from "next/headers";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { WelcomeFrame } from "@/components/brand-mark";
import { api, data } from "@/lib/api";
import { LAST_BRAND_COOKIE, openingBrand } from "@/lib/last-brand";
import { can, canOrgWide, rightsIn } from "@/lib/roles";

import { addBrand } from "./actions";

export const metadata: Metadata = { title: "Add a brand" };

export default async function NewBrand({ params }: { params: Promise<{ org: string }> }) {
  const { org } = await params;
  const client = await api(`/o/${org}/brands/new`);
  const [me, brands] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands", { params: { path: { org_id: org } } }).then((r) => data(r)),
  ]);
  const membership = me.memberships.find((m) => m.organization_id === org);
  if (!membership) notFound();
  const right = can(rightsIn(me, org), "brand.manage");
  // A new brand is the whole business's: not for someone limited to some brands (t2-09).
  const allowed = canOrgWide(me, org, "brand.manage");
  // A new brand starts in the same time zone and language as the business's first brand.
  const like = brands.find((b) => b.status === "active") ?? brands[0];
  // Back goes to the brand the person was working in (the one the shell remembers), not the first.
  const from = openingBrand(brands, (await cookies()).get(LAST_BRAND_COOKIE)?.value);
  return (
    <WelcomeFrame>
      <div className="w-full max-w-[34rem]">
        <div className="mb-8 flex flex-col items-center gap-4 text-center">
          <Art name="sprout" size={96} eager className="art-float" />
          <h1 className="mos-premium text-[2.25rem] leading-[1.1] text-balance">Add a brand</h1>
          <p className="max-w-sm text-balance text-[0.9375rem] leading-relaxed text-fg-muted">
            A brand of {membership.organization_name} with its own goals, posts and accounts. A few short setup steps
            come next.
          </p>
        </div>
        <div data-slot="card" className="mos-liquid welcome-card w-full p-7 sm:p-8">
          {allowed ? (
            <ActionForm action={addBrand} submitLabel="Add brand" pendingLabel="Adding…">
              <input type="hidden" name="org" value={org} />
              {like ? <input type="hidden" name="timezone" value={like.timezone} /> : null}
              {like ? <input type="hidden" name="default_language" value={like.default_language} /> : null}
              <Field id="name" label="Brand name" hint="The name your customers know this brand by.">
                <Input id="name" name="name" required maxLength={200} pattern=".*\S.*" className="h-12 text-[0.9375rem]" />
              </Field>
            </ActionForm>
          ) : right ? (
            <InlineAlert tone="info" title="Only someone who works on every brand adds brands.">
              You work on some of the brands, so ask someone with access to all of them to add it for you.
            </InlineAlert>
          ) : (
            <InlineAlert tone="info" title="Only people whose role lets them add brands do this.">
              Ask one of them to add it for you.
            </InlineAlert>
          )}
        </div>
        <p className="mt-6 text-center text-[0.8125rem]">
          <Link href={from ? `/o/${org}/b/${from.id}/home` : "/o"} className="text-fg-muted underline hover:text-fg">
            Back
          </Link>
        </p>
      </div>
    </WelcomeFrame>
  );
}

import { Badge, InlineAlert } from "@mos/ui";
import { ChevronRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";

import { Art } from "@/components/art";
import { WelcomeFrame } from "@/components/brand-mark";
import { api, data } from "@/lib/api";
import { initial } from "@/lib/names";
import { SITE_NAME } from "@/lib/site";

import { CreateOrganizationForm } from "./create-org-form";

export const metadata: Metadata = { title: "Your businesses" };

export default async function Organizations({
  searchParams,
}: {
  searchParams: Promise<{ notice?: string }>;
}) {
  const { notice } = await searchParams;
  const client = await api("/o");
  const me = data(await client.GET("/api/v1/me"));
  const first = me.memberships.length === 0;
  const account = (
    <form action="/auth/logout" method="post" className="flex min-w-0 items-center gap-3 text-[13px] text-fg-muted">
      <span className="hidden truncate sm:inline">Signed in as {me.email}</span>
      <button
        className="rounded-full px-3 py-1.5 font-medium text-fg transition-colors duration-150 hover:bg-fg/5"
        type="submit"
      >
        Sign out
      </button>
    </form>
  );
  return (
    <WelcomeFrame aside={account}>
      <div className={`w-full ${first ? "max-w-[34rem]" : "max-w-[44rem]"}`}>
        <div className="mb-8 flex flex-col items-center gap-4 text-center">
          <Art name={first ? "sprout" : "building"} size={104} eager className="art-float" />
          <h1 className="mos-premium text-[2.5rem] leading-[1.1] text-balance sm:text-[2.875rem]">
            {first ? (
              <>
                Welcome to <em>{SITE_NAME}</em>
              </>
            ) : (
              "Your businesses"
            )}
          </h1>
          <p className="max-w-sm text-[15px] leading-relaxed text-fg-muted">
            {first
              ? <>
                  Name your business and your AI marketing team <span className="mos-hand">moves in</span>. A few
                  short setup steps come next.
                </>
              : "Open one to pick up where you left off, or add another."}
          </p>
        </div>
        {notice === "suspended" ? (
          <div className="mb-6">
            <InlineAlert tone="warning" title="That organization is suspended">
              <p>
                The platform operator has suspended it, so nobody can open it and nothing it set up is published,
                sent or spent. Its data is kept. Contact support to have it resumed.
              </p>
            </InlineAlert>
          </div>
        ) : null}
        <div className={first ? "" : "grid items-start gap-5 md:grid-cols-2"}>
          {first ? null : (
            <section aria-labelledby="open-business" className="mos-liquid welcome-card p-3">
              <h2 id="open-business" className="px-3 pt-3 pb-2 text-[13px] font-medium text-fg-muted">
                Open a business
              </h2>
              <ul className="flex flex-col">
                {me.memberships.map((m) => (
                  <li key={m.organization_id}>
                    {m.organization_status === "suspended" ? (
                      <span className="flex items-center gap-3 rounded-2xl px-3 py-2.5 text-fg-muted">
                        <span aria-hidden="true" className="welcome-initial opacity-50">
                          {initial(m.organization_name)}
                        </span>
                        <span className="flex-1 truncate font-medium">{m.organization_name}</span>
                        <Badge tone="warning">Suspended</Badge>
                      </span>
                    ) : (
                      <Link
                        className="group flex items-center gap-3 rounded-2xl px-3 py-2.5 transition-colors duration-150 hover:bg-fg/5"
                        href={`/o/${m.organization_id}`}
                      >
                        <span aria-hidden="true" className="welcome-initial">
                          {initial(m.organization_name)}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate font-medium">{m.organization_name}</span>
                          <span className="block text-[12px] text-fg-muted">
                            {m.role.charAt(0).toUpperCase() + m.role.slice(1)}
                          </span>
                        </span>
                        <ChevronRight
                          aria-hidden="true"
                          className="size-4 text-fg-muted transition-transform duration-150 group-hover:translate-x-0.5"
                        />
                      </Link>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
          <section aria-labelledby="new-business" className="mos-liquid welcome-card p-6 sm:p-8">
            <h2 id="new-business" className="mb-5 text-lg font-semibold">
              {first ? "Your business" : "Add another business"}
            </h2>
            <CreateOrganizationForm />
          </section>
        </div>
        <p className="mt-8 text-center text-[12px] text-fg-muted">
          Your AI team never posts, sends or spends without the rules you set.
        </p>
      </div>
    </WelcomeFrame>
  );
}

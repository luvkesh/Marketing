import { Badge, Card, InlineAlert } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { Art } from "@/components/art";
import { api, data } from "@/lib/api";
import { SITE_NAME } from "@/lib/site";

import { CreateOrganizationForm } from "./create-org-form";

export const metadata: Metadata = { title: "Organizations" };

export default async function Organizations({
  searchParams,
}: {
  searchParams: Promise<{ notice?: string }>;
}) {
  const { notice } = await searchParams;
  const client = await api("/o");
  const me = data(await client.GET("/api/v1/me"));
  const first = me.memberships.length === 0;
  return (
    <main className={`mx-auto px-4 py-12 ${first ? "max-w-md" : "max-w-3xl"}`}>
      <div className="mb-8 flex flex-col items-center gap-3 text-center">
        <Art name={first ? "sprout" : "building"} size={88} />
        <h1 className="text-2xl font-semibold tracking-tight">
          {first ? `Welcome to ${SITE_NAME}` : "Your businesses"}
        </h1>
        <p className="max-w-sm text-sm text-fg-muted">
          {first
            ? "Name your business and your AI marketing team moves in. A few short setup steps come next."
            : "Open one to pick up where you left off."}
        </p>
      </div>
      {notice === "suspended" ? (
        <div className="mb-6">
          <InlineAlert tone="warning" title="That organization is suspended">
            <p>
              The platform operator has suspended it, so nobody can open it and nothing it set up is published, sent or
              spent. Its data is kept. Contact support to have it resumed.
            </p>
          </InlineAlert>
        </div>
      ) : null}
      <div className={first ? "" : "grid gap-6 md:grid-cols-2"}>
        {first ? null : (
          <Card>
            <h2 className="mb-3 font-medium">Open a business</h2>
            <ul className="flex flex-col gap-2">
              {me.memberships.map((m) => (
                <li key={m.organization_id} className="flex items-center justify-between gap-2">
                  {m.organization_status === "suspended" ? (
                    <span className="font-medium text-fg-muted">{m.organization_name}</span>
                  ) : (
                    <Link className="font-medium text-accent hover:underline" href={`/o/${m.organization_id}`}>
                      {m.organization_name}
                    </Link>
                  )}
                  <span className="flex gap-2">
                    {m.organization_status === "suspended" ? <Badge tone="warning">Suspended</Badge> : null}
                    <Badge>{m.role.charAt(0).toUpperCase() + m.role.slice(1)}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          </Card>
        )}
        <Card>
          <h2 className="mb-3 font-medium">{first ? "Your business" : "Add another business"}</h2>
          <CreateOrganizationForm />
        </Card>
      </div>
      <form
        action="/auth/logout"
        method="post"
        className="mt-8 flex flex-wrap items-center justify-center gap-x-2 text-sm text-fg-muted"
      >
        <span>Signed in as {me.email}</span>
        <span aria-hidden="true">·</span>
        <button className="underline" type="submit">
          Sign out
        </button>
      </form>
    </main>
  );
}

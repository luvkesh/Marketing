import { Badge, Card, InlineAlert, PageHeader } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";

import { api, data } from "@/lib/api";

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
  return (
    <main className="mx-auto max-w-3xl px-4 py-12">
      <PageHeader title="Organizations" description={`Signed in as ${me.email}`} />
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
      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <h2 className="mb-3 font-medium">Your organizations</h2>
          {me.memberships.length === 0 ? (
            <p className="text-sm text-fg-muted">You are not a member of any organization yet.</p>
          ) : (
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
                    <Badge>{m.role}</Badge>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card>
          <h2 className="mb-3 font-medium">Create an organization</h2>
          <CreateOrganizationForm />
        </Card>
      </div>
      <form action="/auth/logout" method="post" className="mt-8">
        <button className="text-sm text-fg-muted underline" type="submit">
          Sign out
        </button>
      </form>
    </main>
  );
}

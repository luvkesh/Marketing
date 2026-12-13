import { Badge, Card, PageHeader } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";

import { CreateOrganizationForm } from "./create-org-form";

export default async function Organizations() {
  const client = await api("/o");
  const me = data(await client.GET("/api/v1/me"));
  return (
    <main className="mx-auto max-w-3xl px-4 py-12">
      <PageHeader title="Organizations" description={`Signed in as ${me.email}`} />
      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <h2 className="mb-3 font-medium">Your organizations</h2>
          {me.memberships.length === 0 ? (
            <p className="text-sm text-fg-muted">You are not a member of any organization yet.</p>
          ) : (
            <ul className="flex flex-col gap-2">
              {me.memberships.map((m) => (
                <li key={m.organization_id} className="flex items-center justify-between gap-2">
                  <Link className="font-medium text-accent hover:underline" href={`/o/${m.organization_id}`}>
                    {m.organization_name}
                  </Link>
                  <Badge>{m.role}</Badge>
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

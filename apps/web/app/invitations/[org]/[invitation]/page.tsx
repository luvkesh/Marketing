import { isProblem } from "@mos/api-client";
import { Button, Card, InlineAlert } from "@mos/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { LocalMoment } from "@/components/local-moment";
import { canAddAccount } from "@/lib/accounts";
import { readAccounts } from "@/lib/auth";
import { invitationProblem, roleLabel } from "@/lib/team";

import { invitationAccount } from "./account";
import { acceptInvitation } from "./actions";
import { invitationPath } from "./path";

export const metadata: Metadata = { title: "Invitation" };

export const dynamic = "force-dynamic";

function Frame({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="mx-auto mt-24 max-w-lg px-4">
      <Card className="flex flex-col gap-4">
        <h1 className="text-lg font-semibold">{title}</h1>
        {children}
      </Card>
    </main>
  );
}

/** Where an invitation link leads: sign in, see what you are invited to, accept. */
export default async function InvitationPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; invitation: string }>;
  searchParams: Promise<{ token?: string | string[] }>;
}) {
  const { org, invitation } = await params;
  const raw = (await searchParams).token;
  const token = (Array.isArray(raw) ? raw[0] : raw) ?? "";
  if (!token) {
    return (
      <Frame title="Invitation">
        <InlineAlert tone="danger" title={invitationProblem(undefined)} />
      </Frame>
    );
  }
  const here = invitationPath(org, invitation, token);
  const { session, client } = await invitationAccount(org, invitation, token);
  const result = await client.POST("/api/v1/invitations/preview", {
    body: { organization_id: org, invitation_id: invitation, token },
  });
  if (result.response.status === 401) redirect(`/auth/login?returnTo=${encodeURIComponent(here)}`);
  if (!result.data) {
    const code = isProblem(result.error) ? result.error.code : undefined;
    return (
      <Frame title="Invitation">
        <InlineAlert tone="danger" title={invitationProblem(code)} />
        <Link className="text-sm underline" href="/o">
          Go to your organizations
        </Link>
      </Frame>
    );
  }
  const found = result.data;
  return (
    <Frame title={`Join ${found.organization_name}`}>
      <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[8rem_1fr]">
        <dt className="text-fg-muted">Role</dt>
        <dd>{roleLabel(found.role)}</dd>
        <dt className="text-fg-muted">Brands</dt>
        <dd>{found.brand_names === null ? "All brands" : found.brand_names.join(", ")}</dd>
        <dt className="text-fg-muted">Invited by</dt>
        <dd>{found.invited_by_email ?? "A former member"}</dd>
        <dt className="text-fg-muted">For</dt>
        <dd>{found.email}</dd>
        <dt className="text-fg-muted">Expires</dt>
        {/* The person invited has no business clock here yet: their own. */}
        <dd>
          <LocalMoment iso={found.expires_at} />
        </dd>
      </dl>
      {found.for_signed_in_person ? (
        <ActionForm
          action={acceptInvitation.bind(null, org, invitation, token)}
          submitLabel="Accept and join"
          pendingLabel="Joining…"
        />
      ) : (
        <>
          <InlineAlert tone="warning" title={`This invitation is for ${found.email}.`}>
            You are signed in as {session.email}. Add {found.email} as another account to accept it; you stay
            signed in as {session.email} too.
          </InlineAlert>
          {canAddAccount(await readAccounts()) ? (
            <Button asChild variant="secondary">
              <Link href={`/auth/login?${new URLSearchParams({ add: "1", hint: found.email, returnTo: here }).toString()}`}>
                Add {found.email}
              </Link>
            </Button>
          ) : (
            <p className="text-sm text-fg-muted">
              Five accounts are signed in here already. Sign out of one on{" "}
              <Link className="underline" href="/o">
                your businesses
              </Link>{" "}
              first.
            </p>
          )}
        </>
      )}
    </Frame>
  );
}

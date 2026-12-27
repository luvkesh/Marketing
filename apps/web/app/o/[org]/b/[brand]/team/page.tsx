import {
  Badge,
  buttonVariants,
  Card,
  EmptyState,
  Field,
  InlineAlert,
  Input,
  PageHeader,
  Select,
} from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { BrandAccess } from "@/components/brand-access";
import { ConfirmAction } from "@/components/confirm-action";
import { BusinessMark } from "@/components/business-mark";
import { Art } from "@/components/art";
import { api, data } from "@/lib/api";
import {
  brandSummary,
  canGive,
  grantableRoles,
  memberRoleLabel,
  myRights,
  PRIVILEGED_ROLES,
  roleChoice,
  roleLabel,
  roleRetired,
  rolesHolding,
  teamMessage,
} from "@/lib/team";

import { changeAccess, invite, setMemberStatus, stepDown, withdrawInvitation } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";


export default async function Team({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[]; edit?: string }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const query = await searchParams;
  const done = teamMessage(query.done);
  const base = `/o/${org}/b/${brand}/team`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [me, members, brands, invitations, roleList] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/invitations", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/roles", orgPath).then((r) => data(r, base)),
  ]);
  // Each brand's own logo (media library, else the website scan); none shows its letter.
  const logos = new Map(
    await Promise.all(
      brands.map(async (b) => {
        const url = await client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/logo", { params: { path: { org_id: org, brand_id: b.id } } })
          .then((r) => r.data?.url ?? null)
          .catch(() => null);
        return [b.id, url] as const;
      }),
    ),
  );
  const brandTile = (b: (typeof brands)[number]) => ({
    value: b.id,
    label: b.name,
    icon: <BusinessMark id={b.id} name={b.name} logo={logos.get(b.id) ?? null} size="lg" />,
  });
  const myMembership = me.memberships.find((m) => m.organization_id === org);
  const myRole = myMembership?.role ?? "viewer";
  const mine = members.find((m) => m.user_id === me.id);
  // Rights, not role names, decide what shows: a business's own role may hold members.manage.
  const rights = myRights(roleList, mine);
  const canManage = rights.has("members.manage");
  // People limited to some brands may invite only to those brands.
  const myBrands = mine?.brand_ids ?? null;
  const invitable = myBrands === null ? brands : brands.filter((b) => myBrands.includes(b.id));
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const roles = grantableRoles(myRole).filter((r) =>
    canGive(roleList.built_in.find((b) => b.name === r.value)?.permissions ?? [], rights),
  );
  const ownRoles = roleList.custom.filter((r) => r.status === "active" && canGive(r.permissions, rights));
  const roleOptions = [
    ...roles.map((r) => ({ value: r.value as string, label: r.label })),
    ...ownRoles.map((r) => ({ value: `custom:${r.id}`, label: r.name })),
  ];
  // Who may invite people and change rights, named from the roles list (own roles too).
  const managers = rolesHolding(roleList, "members.manage");
  // The roles offered that ask the person inviting to confirm it's you.
  const privilegedOffered = roles.filter((r) => PRIVILEGED_ROLES.includes(r.value)).map((r) => r.label);
  // Nobody leaves on their own (owner, 2026-12-23): someone else who manages the team
  // removes them. A Super Admin may step down to Admin while another Super Admin stays,
  // so the business always keeps one (the API checks again, one change at a time).
  const otherOwners = members.filter((m) => m.role === "owner" && m.status === "active" && m.user_id !== me.id).length;
  const canStepDown = mine?.status === "active" && mine.role === "owner" && otherOwners > 0;
  // An invitation names who sent it by their name when they are still on the team.
  const inviter = (email: string | null | undefined) => {
    if (!email) return "a former member";
    const found = members.find((m) => m.email === email);
    return found?.name ? `${found.name} (${email})` : email;
  };
  // Super Admins' access is changed only by Super Admins (the API refuses others), and
  // nobody changes a member who holds rights they do not.
  const memberRights = (m: (typeof members)[number]) => [...myRights(roleList, m)];
  const canChange = (role: string, held: readonly string[] = []) =>
    canManage && (role !== "owner" || myRole === "owner") && canGive(held, rights);
  // A manager limited to some brands changes only members limited to brands among theirs.
  const withinMyBrands = (ids: string[] | null) => myBrands === null || (ids !== null && ids.every((id) => myBrands.includes(id)));
  // The member whose rights are open for change (?edit=), when this person may change them.
  const editing = members.find(
    (m) =>
      m.id === query.edit &&
      m.user_id !== me.id &&
      m.status === "active" &&
      canChange(m.role, memberRights(m)) &&
      withinMyBrands(m.brand_ids),
  );

  return (
    <>
      <PageHeader
        title="Team"
        description={
          canManage
            ? "Who can use this account, and what each person may do. The Super Admin has every right; everyone else has only the rights of their role, on the brands you choose."
            : "Who can use this account, and what each person may do. The Super Admin has every right; everyone else has only the rights of their role, on the brands chosen for them."
        }
        actions={
          <Link href={`${base}/roles`} className={buttonVariants({ variant: "secondary" })}>
            Roles and rights
          </Link>
        }
      />
      <div className="flex max-w-5xl flex-col gap-4">
        {done ? <InlineAlert tone="success" title={done} /> : null}
        <Card className="overflow-x-auto p-0" role="region" aria-label="Members" tabIndex={0}>
          {/* On phones each member is a stacked block (person, then role, brands and status, then the button). */}
          <table className="w-full text-sm max-sm:block">
            <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted max-sm:hidden">
              <tr>
                <th className="min-w-64 px-4 py-2 font-medium">Person</th>
                <th className="px-4 py-2 font-medium">Role</th>
                <th className="px-4 py-2 font-medium">Brands</th>
                <th className="px-4 py-2 font-medium">Status</th>
                {canManage ? <th className="px-4 py-2 font-medium">Change</th> : null}
              </tr>
            </thead>
            <tbody className="divide-y divide-border max-sm:block">
              {members.map((m) => {
                const self = m.user_id === me.id;
                return (
                  <tr key={m.id} aria-label={m.email} className="max-sm:block max-sm:py-2">
                    <td className="px-4 py-2 max-sm:block max-sm:py-1">
                      <p className="font-medium wrap-anywhere">
                        {m.name ?? m.email} {self ? <Badge tone="info">You</Badge> : null}
                      </p>
                      {m.name ? <p className="text-[0.8125rem] text-fg-muted wrap-anywhere">{m.email}</p> : null}
                    </td>
                    <td className="max-w-56 px-4 py-2 max-sm:block max-sm:max-w-none max-sm:py-1">
                      <span className="text-fg-muted sm:hidden">Role: </span>
                      <span className="line-clamp-2 wrap-break-word" title={memberRoleLabel(m, roleList)}>
                        {memberRoleLabel(m, roleList)}
                      </span>
                    </td>
                    <td className="px-4 py-2 text-fg-muted max-sm:block max-sm:py-1 sm:whitespace-nowrap">
                      <span className="sm:hidden">Brands: </span>
                      {brandSummary(m.brand_ids, brandName)}
                    </td>
                    <td className="px-4 py-2 max-sm:block max-sm:py-1">
                      <span className="text-fg-muted sm:hidden">Status: </span>
                      <Badge tone={m.status === "active" ? "success" : "neutral"}>
                        {m.status === "revoked" ? "Removed" : m.status.charAt(0).toUpperCase() + m.status.slice(1)}
                      </Badge>
                    </td>
                    {canManage ? (
                      <td className="px-4 py-2 max-sm:block max-sm:py-1 max-sm:empty:hidden">
                        {self ? (
                          canStepDown ? (
                            <ConfirmAction
                              action={stepDown.bind(null, org, brand, m.id)}
                              label="Step down to Admin"
                              question="Step down to Admin? You keep working here, but you can no longer delete the business, export it, manage budgets or change other Super Admins. Another Super Admin can make you one again."
                              confirmLabel="Yes, step down"
                              cancelLabel="Stay Super Admin"
                              pendingLabel="Stepping down…"
                            />
                          ) : (
                            <span className="text-[0.8125rem] text-fg-muted">
                              {mine?.role === "owner" ? "The business needs at least one Super Admin." : "To leave, ask someone else who manages the team to remove you."}
                            </span>
                          )
                        ) : !canChange(m.role, memberRights(m)) || !withinMyBrands(m.brand_ids) ? null : m.status === "active" ? (
                          <Link
                            href={`${base}?edit=${m.id}#change-rights`}
                            className={buttonVariants({ variant: "secondary", size: "sm" })}
                            aria-current={editing?.id === m.id ? "true" : undefined}
                          >
                            Change rights<span className="sr-only"> for {m.name ?? m.email}</span>
                          </Link>
                        ) : roleRetired(m, roleList) ? (
                          // Their role was retired while they were away: they come back with another.
                          <ActionForm
                            action={setMemberStatus.bind(null, org, brand, m.id, "active")}
                            submitLabel="Restore"
                            submitAriaLabel={`Restore ${m.email}`}
                            variant="secondary"
                            size="sm"
                            resumeKey={m.id}
                            className="flex flex-wrap items-end gap-2"
                          >
                            <Select name="role" aria-label={`Role for ${m.email}`} required defaultValue="">
                              <option value="" disabled>
                                Choose a role
                              </option>
                              {roleOptions.map((r) => (
                                <option key={r.value} value={r.value}>
                                  {r.label}
                                </option>
                              ))}
                            </Select>
                          </ActionForm>
                        ) : (
                          <ActionForm
                            action={setMemberStatus.bind(null, org, brand, m.id, "active")}
                            submitLabel="Restore"
                            submitAriaLabel={`Restore ${m.email}`}
                            variant="secondary"
                            size="sm"
                            resumeKey={m.id}
                            className="flex items-end"
                          />
                        )}
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>

        {editing ? (
          <Card id="change-rights" role="region" aria-label={`Change rights for ${editing.email}`} className="flex flex-col gap-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="font-medium">Change rights for {editing.name ?? editing.email}</h2>
                <p className="text-[0.8125rem] text-fg-muted">
                  Now: {memberRoleLabel(editing, roleList)} on {editing.brand_ids === null ? "all brands" : brandSummary(editing.brand_ids, brandName)}.
                </p>
              </div>
              <Link href={base} className={buttonVariants({ variant: "ghost", size: "sm" })}>
                Cancel
              </Link>
            </div>
            <ActionForm
              action={changeAccess.bind(null, org, brand, editing.id)}
              submitLabel="Save rights"
              className="flex flex-col gap-5"
            >
              {/* Saving with the same role changes only the brands; it never changes the role. */}
              <input type="hidden" name="current_role" value={roleChoice(editing)} />
              <Field id="edit-role" label="Role" hint="See what each role can do on Roles and rights.">
                <Select id="edit-role" name="role" defaultValue={roleChoice(editing)}>
                  {roleOptions.some((r) => r.value === roleChoice(editing)) ? null : (
                    // Their role is not one that can be given now (retired): it stays unless another is chosen.
                    <option value={roleChoice(editing)}>{memberRoleLabel(editing, roleList)}</option>
                  )}
                  {roleOptions.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}
                    </option>
                  ))}
                </Select>
              </Field>
              <BrandAccess
                legend="Which brands"
                tilesLegend="Brands they work on"
                allLabel="All brands, including ones added later"
                someLabel="Only the brands ticked below"
                allIcon={<Art name="globe" size={24} />}
                someIcon={<Art name="building" size={24} />}
                allowAll={myBrands === null}
                defaultAll={editing.brand_ids === null}
                defaultBrands={editing.brand_ids ?? []}
                brands={invitable.map(brandTile)}
              />
            </ActionForm>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
              <p className="text-[0.8125rem] text-fg-muted">Removing them stops their access at once. You can restore them later.</p>
              <ActionForm
                action={setMemberStatus.bind(null, org, brand, editing.id, "revoked")}
                submitLabel="Remove from team"
                variant="danger-quiet"
                className="flex"
              />
            </div>
          </Card>
        ) : null}

        <Card role="region" aria-label="Open invitations" className="flex flex-col gap-3">
          <h2 className="font-medium">Open invitations</h2>
          {invitations.length === 0 ? (
            <EmptyState title="No open invitations">
              {canManage ? "Invite someone below." : null}
            </EmptyState>
          ) : (
            <ul className="flex flex-col divide-y divide-border">
              {invitations.map((i) => (
                // Keyed by address: a new link replaces the invitation (a new id), and the
                // row must stay put to show that link.
                <li key={i.email} aria-label={`Invitation for ${i.email}`} className="flex min-w-0 flex-col gap-2 py-3 first:pt-0 last:pb-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="min-w-0 font-medium wrap-anywhere">{i.email}</span>
                    <Badge tone="neutral">{roleLabel(i.role)}</Badge>
                    {i.status === "expired" ? <Badge tone="warning">Expired</Badge> : null}
                  </div>
                  <p className="text-[0.8125rem] text-fg-muted">
                    {brandSummary(i.brand_ids, brandName)} · invited by {inviter(i.invited_by_email)} ·{" "}
                    {i.status === "expired" ? "expired" : "expires"} {when(i.expires_at)}
                  </p>
                  {canChange(i.role, roleList.built_in.find((b) => b.name === i.role)?.permissions ?? []) &&
                  withinMyBrands(i.brand_ids) ? (
                    // Both forms lay their buttons into this row (`contents`); what they answer
                    // (a message, the new link) goes on its own full-width line under the buttons.
                    <div className="flex flex-wrap items-start gap-2 [&>form>*:not(:last-child)]:order-last [&>form>*:not(:last-child)]:basis-full">
                      {/* The link is shown only once; a new one replaces the invitation, same role and brands. */}
                      <ActionForm
                        action={invite.bind(null, org, brand)}
                        submitLabel="New link"
                        submitAriaLabel={`New link for ${i.email}`}
                        pendingLabel="Making a link…"
                        variant="secondary"
                        className="contents"
                      >
                        <input type="hidden" name="renew" value="1" />
                        <input type="hidden" name="email" value={i.email} />
                        <input type="hidden" name="role" value={i.role} />
                        <input type="hidden" name="brands" value={i.brand_ids === null ? "all" : "some"} />
                        {(i.brand_ids ?? []).map((id) => (
                          <input key={id} type="hidden" name="brand_id" value={id} />
                        ))}
                      </ActionForm>
                      <ActionForm
                        action={withdrawInvitation.bind(null, org, brand, i.id)}
                        submitLabel="Withdraw"
                        variant="secondary"
                        className="contents"
                      />
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Card>

        {canManage ? (
          <Card role="region" aria-label="Invite someone" className="flex flex-col gap-3">
            <h2 className="font-medium">Invite someone</h2>
            <p className="text-[0.8125rem] text-fg-muted">
              You get a link to send them; no email is sent from here yet. They sign in with this email address to
              accept. Inviting a Super Admin, admin or approver asks you to confirm it&apos;s you with your sign-in code. To
              give someone one of your own roles, invite them as a viewer, then change their rights here once they join.
            </p>
            <ActionForm action={invite.bind(null, org, brand)} submitLabel="Create invitation" resetOnSuccess>
              <Field id="invite-email" label="Email">
                <Input id="invite-email" name="email" type="email" maxLength={320} required autoComplete="off" />
              </Field>
              <Field
                id="invite-role"
                label="Role"
                hint={
                  privilegedOffered.length
                    ? `${privilegedOffered.join(", ")} ${privilegedOffered.length === 1 ? "needs" : "need"} you to confirm it's you first.`
                    : undefined
                }
              >
                <Select id="invite-role" name="role" defaultValue="marketer">
                  {roles.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}: {r.hint}
                    </option>
                  ))}
                </Select>
              </Field>
              <BrandAccess
                legend="Brands"
                tilesLegend="Brands to share"
                allLabel="All brands, including ones added later"
                someLabel="Only these brands"
                allIcon={<Art name="globe" size={24} />}
                someIcon={<Art name="building" size={24} />}
                allowAll={myBrands === null}
                defaultAll
                brands={invitable.map(brandTile)}
              />
            </ActionForm>
          </Card>
        ) : (
          <p className="text-[0.8125rem] text-fg-muted">
            Your role can&apos;t invite people or change rights. People whose role allows it: {managers}. To leave this business, ask one of them to remove you.
          </p>
        )}
      </div>
    </>
  );
}

import { Badge, Card, EmptyState, Field, InlineAlert, Input, OptionTiles, PageHeader, Segmented, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { api, data } from "@/lib/api";
import {
  brandSummary,
  grantableRoles,
  MANAGING_ROLES,
  PRIVILEGED_ROLES,
  roleLabel,
  teamMessage,
} from "@/lib/team";

import { changeRole, invite, setMemberStatus, withdrawInvitation } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime } from "@/lib/when";


export default async function Team({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateTime(iso, zone);
  const done = teamMessage((await searchParams).done);
  const base = `/o/${org}/b/${brand}/team`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [me, members, brands, invitations] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/invitations", orgPath).then((r) => data(r, base)),
  ]);
  const myRole = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const mine = members.find((m) => m.user_id === me.id);
  const canManage = MANAGING_ROLES.includes(myRole);
  // People limited to some brands may invite only to those brands.
  const myBrands = mine?.brand_ids ?? null;
  const invitable = myBrands === null ? brands : brands.filter((b) => myBrands.includes(b.id));
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const roles = grantableRoles(myRole);
  // Owners' access is changed only by owners (the API refuses others).
  const canChange = (role: string) => canManage && (role !== "owner" || myRole === "owner");

  return (
    <>
      <PageHeader title="Team" description="Who can use this account, and what each person may do." />
      <div className="flex max-w-5xl flex-col gap-4">
        {done ? <InlineAlert tone="success" title={done} /> : null}
        <Card className="overflow-x-auto p-0" role="region" aria-label="Members" tabIndex={0}>
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Person</th>
                <th className="px-4 py-2 font-medium">Role</th>
                <th className="px-4 py-2 font-medium">Brands</th>
                <th className="px-4 py-2 font-medium">Status</th>
                {canManage ? <th className="px-4 py-2 font-medium">Change</th> : null}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {members.map((m) => {
                const self = m.user_id === me.id;
                return (
                  <tr key={m.id} aria-label={m.email}>
                    <td className="px-4 py-2">
                      <p className="font-medium wrap-anywhere">
                        {m.name ?? m.email} {self ? <Badge tone="info">You</Badge> : null}
                      </p>
                      {m.name ? <p className="text-[13px] text-fg-muted wrap-anywhere">{m.email}</p> : null}
                    </td>
                    <td className="px-4 py-2">{roleLabel(m.role)}</td>
                    <td className="px-4 py-2 text-fg-muted">{brandSummary(m.brand_ids, brandName)}</td>
                    <td className="px-4 py-2">
                      <Badge tone={m.status === "active" ? "success" : "neutral"}>
                        {m.status === "revoked" ? "Removed" : m.status.charAt(0).toUpperCase() + m.status.slice(1)}
                      </Badge>
                    </td>
                    {canManage ? (
                      <td className="px-4 py-2">
                        {self || !canChange(m.role) ? null : m.status === "active" ? (
                          <div className="flex flex-wrap items-end gap-2">
                            <ActionForm
                              action={changeRole.bind(null, org, brand, m.id)}
                              submitLabel="Save role"
                              variant="secondary"
                              className="flex items-end gap-2"
                            >
                              <Field id={`role-${m.id}`} label="Role">
                                <Select id={`role-${m.id}`} name="role" defaultValue={m.role}>
                                  {roles.map((r) => (
                                    <option key={r.value} value={r.value}>
                                      {r.label}
                                    </option>
                                  ))}
                                </Select>
                              </Field>
                            </ActionForm>
                            <ActionForm
                              action={setMemberStatus.bind(null, org, brand, m.id, "revoked")}
                              submitLabel="Remove"
                              variant="danger"
                              className="flex items-end"
                            />
                          </div>
                        ) : (
                          <ActionForm
                            action={setMemberStatus.bind(null, org, brand, m.id, "active")}
                            submitLabel="Restore"
                            variant="secondary"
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

        <Card role="region" aria-label="Open invitations" className="flex flex-col gap-3">
          <h2 className="font-medium">Open invitations</h2>
          {invitations.length === 0 ? (
            <EmptyState title="No open invitations">
              {canManage ? "Invite someone below." : "Owners and admins invite people."}
            </EmptyState>
          ) : (
            <ul className="flex flex-col divide-y divide-border">
              {invitations.map((i) => (
                <li key={i.id} aria-label={`Invitation for ${i.email}`} className="flex min-w-0 flex-col gap-2 py-3 first:pt-0 last:pb-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="min-w-0 font-medium wrap-anywhere">{i.email}</span>
                    <Badge tone="neutral">{roleLabel(i.role)}</Badge>
                    {i.status === "expired" ? <Badge tone="warning">Expired</Badge> : null}
                  </div>
                  <p className="text-[13px] text-fg-muted">
                    {brandSummary(i.brand_ids, brandName)} · invited by {i.invited_by_email ?? "a former member"} ·{" "}
                    {i.status === "expired" ? "expired" : "expires"} {when(i.expires_at)}
                  </p>
                  {canChange(i.role) ? (
                    <ActionForm
                      action={withdrawInvitation.bind(null, org, brand, i.id)}
                      submitLabel="Withdraw"
                      variant="secondary"
                      className="flex"
                    />
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Card>

        {canManage ? (
          <Card role="region" aria-label="Invite someone" className="flex flex-col gap-3">
            <h2 className="font-medium">Invite someone</h2>
            <p className="text-[13px] text-fg-muted">
              You get a link to send them; no email is sent from here yet. They sign in with this email address to
              accept. Inviting an owner, admin or approver asks you to confirm it&apos;s you with your second factor.
            </p>
            <ActionForm action={invite.bind(null, org, brand)} submitLabel="Create invitation" resetOnSuccess>
              <Field id="invite-email" label="Email">
                <Input id="invite-email" name="email" type="email" maxLength={320} required autoComplete="off" />
              </Field>
              <Field
                id="invite-role"
                label="Role"
                hint={roles
                  .filter((r) => PRIVILEGED_ROLES.includes(r.value))
                  .map((r) => r.label)
                  .join(", ")
                  .concat(" need you to confirm it's you first.")}
              >
                <Select id="invite-role" name="role" defaultValue="marketer">
                  {roles.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}: {r.hint}
                    </option>
                  ))}
                </Select>
              </Field>
              <Segmented
                name="brands"
                legend="Brands"
                defaultValue={myBrands === null ? "all" : "some"}
                options={[
                  ...(myBrands === null
                    ? [
                        {
                          value: "all",
                          label: "All brands, including ones added later",
                          icon: <Art name="globe" size={24} />,
                        },
                      ]
                    : []),
                  { value: "some", label: "Only these brands", icon: <Art name="building" size={24} /> },
                ]}
              />
              <OptionTiles
                multiple
                name="brand_id"
                legend="Brands to share"
                hideLegend
                options={invitable.map((b) => ({
                  value: b.id,
                  label: b.name,
                  icon: <Art name="building" size={44} />,
                }))}
              />
            </ActionForm>
          </Card>
        ) : (
          <p className="text-[13px] text-fg-muted">Only owners and admins can invite people or change roles.</p>
        )}
      </div>
    </>
  );
}

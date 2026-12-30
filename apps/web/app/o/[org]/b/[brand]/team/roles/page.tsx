import { Badge, buttonVariants, Card, Disclosure, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { RoleBuilder } from "@/components/role-builder";
import { api, data } from "@/lib/api";
import { canGive, myRights, RIGHT_GROUPS, rightLabel, rightsInOrder, roleLabel, ROLES, rolesHolding, teamMessage } from "@/lib/team";

import { archiveRole, createRole, saveRole, setSecondApprover } from "./actions";

/**
 * Roles and rights (backlog 9.1.2): what each built-in role may do, and the business's own
 * roles, made from the same rights. The API checks every rule again (nobody gives rights they
 * do not hold; Super Admin-only rights never go in a role; approving or admin rights ask for a
 * second factor).
 */
export default async function Roles({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand } = await params;
  const done = teamMessage((await searchParams).done);
  const base = `/o/${org}/b/${brand}/team/roles`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [me, members, roleList, organization] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/roles", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}", orgPath).then((r) => data(r, base)),
  ]);
  const secondPerson = organization.second_approver ?? false;
  const mine = members.find((m) => m.user_id === me.id);
  const rights = myRights(roleList, mine);
  const canManage = rights.has("members.manage");
  const grantable = new Set(roleList.grantable_permissions);
  const holders = (id: string) => members.filter((m) => m.custom_role_id === id && m.status !== "revoked").length;
  const active = roleList.custom.filter((r) => r.status === "active");
  const retired = roleList.custom.filter((r) => r.status !== "active");

  // Rights this person may put in a role, and the rights that make a role need a second factor
  // to give: held by Super Admin, admin or approver and by no other built-in role.
  const givable = [...grantable].filter((r) => rights.has(r));
  const privilegedRoles = new Set(["owner", "admin", "approver"]);
  const heldBy = (inside: boolean) =>
    new Set(roleList.built_in.filter((r) => privilegedRoles.has(r.name) === inside).flatMap((r) => r.permissions));
  const others = heldBy(false);
  const privileged = [...heldBy(true)].filter((r) => !others.has(r));

  return (
    <>
      <PageHeader
        title="Roles and rights"
        description="Each person has one role. A role is a set of rights. The Super Admin has every right; make your own roles to give someone just the rights they need."
        actions={
          <Link href={`/o/${org}/b/${brand}/team`} className={buttonVariants({ variant: "secondary" })}>
            Back to Team
          </Link>
        }
      />
      <div className="flex max-w-5xl flex-col gap-4">
        {done ? <InlineAlert tone="success" title={done} /> : null}

        <section aria-label="What each role can do" className="flex flex-col gap-3">
          <h2 className="font-medium">What each role can do</h2>
          {RIGHT_GROUPS.map((g) => (
            <Card key={g.title} className="overflow-x-auto p-0" role="region" aria-label={g.title} tabIndex={0}>
              <div className="flex items-center gap-3 border-b border-border px-4 py-3">
                <Art name={g.art} size={36} />
                <div>
                  <h3 className="font-semibold">{g.title}</h3>
                  <p className="text-[0.8125rem] text-fg-muted">{g.about}</p>
                </div>
              </div>
              <table className="w-full text-sm">
                <thead className="text-left text-[0.8125rem] text-fg-muted">
                  <tr>
                    {/* On phones the table scrolls sideways; the right's name stays put beside the ticks. */}
                    <th className="w-1/3 px-4 py-2 font-medium max-sm:sticky max-sm:left-0 max-sm:z-10 max-sm:min-w-36 max-sm:bg-surface-raised">
                      Right
                    </th>
                    {roleList.built_in.map((r) => (
                      <th key={r.name} className="px-3 py-2 text-center font-medium max-sm:min-w-20">
                        {roleLabel(r.name)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {g.rights.map((right) => (
                    <tr key={right.key}>
                      <td className="px-4 py-1.5 max-sm:sticky max-sm:left-0 max-sm:z-10 max-sm:min-w-36 max-sm:bg-surface-raised max-sm:px-3">
                        <span className="flex items-center gap-2">
                          <Art name={right.art} size={24} className="shrink-0" />
                          <span className="min-w-0">{right.label}</span>
                          {grantable.has(right.key) ? null : <Badge tone="warning">Super Admin only</Badge>}
                        </span>
                      </td>
                      {roleList.built_in.map((r) => {
                        const has = r.permissions.includes(right.key);
                        return (
                          <td key={r.name} className="px-3 py-1.5 text-center">
                            <span aria-hidden="true" className={has ? "font-semibold text-success" : "text-fg-muted"}>
                              {has ? "✓" : "–"}
                            </span>
                            <span className="sr-only">{has ? "Yes" : "No"}</span>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          ))}
        </section>
        <p className="text-[0.8125rem] text-fg-muted">
          {ROLES.map((r) => `${r.label}: ${r.hint}`).join(" ")}
        </p>

        <Card role="region" aria-label="Your own roles" className="flex flex-col gap-3">
          <h2 className="font-medium">Your own roles</h2>
          {active.length === 0 ? (
            <EmptyState title="No roles of your own yet">
              {canManage ? "Make one below, for example “Content writer” with only the content rights." : null}
            </EmptyState>
          ) : (
            <ul className="flex flex-col gap-3">
              {active.map((r) => {
                const count = holders(r.id);
                // The API says whether this person may change it: a brand-limited manager may not change a role held on other brands (t2-07).
                const editable = canManage && r.editable && canGive(r.permissions, rights);
                return (
                  <li key={r.id} aria-label={r.name} className="flex flex-col gap-2 rounded-md border border-border p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{r.name}</span>
                      <Badge tone="neutral">{count === 1 ? "1 person" : `${count} people`}</Badge>
                      {r.privileged ? <Badge tone="info">Needs your second factor to give</Badge> : null}
                    </div>
                    <p className="text-[0.8125rem] text-fg-muted">{rightsInOrder(r.permissions).map(rightLabel).join(" · ")}</p>
                    {editable ? (
                      <div className="flex flex-col items-start gap-2">
                        <Disclosure label="Change this role" openLabel="Close" keepMounted>
                          <ActionForm
                            action={saveRole.bind(null, org, brand, r.id)}
                            submitLabel="Save role"
                            resumeKey={r.id}
                            className="mt-2 flex flex-col gap-3"
                          >
                            <RoleBuilder
                              idPrefix={`role-${r.id}`}
                              initialName={r.name}
                              initialRights={r.permissions}
                              givable={givable}
                              privileged={privileged}
                              starters={false}
                            />
                          </ActionForm>
                        </Disclosure>
                        {count === 0 ? (
                          <ActionForm
                            action={archiveRole.bind(null, org, brand, r.id)}
                            submitLabel="Retire role"
                            variant="danger"
                            className="flex"
                          />
                        ) : (
                          <p className="text-[0.8125rem] text-fg-muted">To retire it, give its people another role first.</p>
                        )}
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
          {retired.length > 0 ? (
            <p className="text-[0.8125rem] text-fg-muted">Retired: {retired.map((r) => r.name).join(", ")}</p>
          ) : null}
        </Card>

        <Card role="region" aria-label="Approving your own work" className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-medium">Approving your own work</h2>
            <Badge tone={secondPerson ? "info" : "neutral"}>
              {secondPerson ? "A second person approves" : "Approvers may approve their own"}
            </Badge>
          </div>
          <p className="text-[0.8125rem] text-fg-muted">
            {secondPerson
              ? "Someone other than the writer approves briefs, main versions and posts. The Super Admin may still approve their own, and so may the only person who can approve."
              : "A Super Admin, and anyone whose role can approve content, may approve briefs, main versions and posts they asked for, with a tick that says so. A role that can only ask never approves."}{" "}
            Agents never approve their own work.
          </p>
          {rights.has("governance.manage") ? (
            <ActionForm
              action={setSecondApprover.bind(null, org, brand, !secondPerson)}
              submitLabel={secondPerson ? "Let approvers approve their own" : "Always ask a second person"}
              variant="secondary"
              className="flex"
            />
          ) : (
            <p className="text-[0.8125rem] text-fg-muted">
              Changed by people whose role lets them set AI controls: {rolesHolding(roleList, "governance.manage")}.
            </p>
          )}
        </Card>

        {canManage ? (
          <Card role="region" aria-label="Make a role" className="flex flex-col gap-3">
            <h2 className="font-medium">Make a role</h2>
            <p className="text-[0.8125rem] text-fg-muted">
              Pick the closest starting point, give it a name, then tap rights on or off. You can only give rights you
              have yourself; a few stay with the Super Admin.
            </p>
            <ActionForm action={createRole.bind(null, org, brand)} submitLabel="Make role">
              <RoleBuilder idPrefix="new-role" givable={givable} privileged={privileged} />
            </ActionForm>
          </Card>
        ) : (
          <p className="text-[0.8125rem] text-fg-muted">
            Roles are made and changed by people whose role lets them invite people and change their rights:{" "}
            {rolesHolding(roleList, "members.manage")}.
          </p>
        )}
      </div>
    </>
  );
}

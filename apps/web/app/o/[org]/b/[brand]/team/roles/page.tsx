import { Badge, buttonVariants, Card, ChipChoice, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { canGive, myRights, RIGHT_GROUPS, rightLabel, roleLabel, ROLES, teamMessage } from "@/lib/team";

import { archiveRole, createRole, saveRole } from "./actions";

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
  const [me, members, roleList] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/roles", orgPath).then((r) => data(r, base)),
  ]);
  const mine = members.find((m) => m.user_id === me.id);
  const rights = myRights(roleList, mine);
  const canManage = rights.has("members.manage");
  const grantable = new Set(roleList.grantable_permissions);
  const holders = (id: string) => members.filter((m) => m.custom_role_id === id && m.status !== "revoked").length;
  const active = roleList.custom.filter((r) => r.status === "active");
  const retired = roleList.custom.filter((r) => r.status !== "active");

  /** The rights tick boxes, by group. Rights you do not hold, or only Super Admins hold, are shown greyed. */
  const rightsPicker = (chosen: readonly string[], prefix: string) =>
    RIGHT_GROUPS.map((g) => (
      <ChipChoice
        key={`${prefix}-${g.title}`}
        name="right"
        legend={g.title}
        defaultValue={chosen}
        options={g.rights.map((r) => ({
          value: r.key,
          label: r.label,
          disabled: !grantable.has(r.key) || !rights.has(r.key),
        }))}
      />
    ));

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

        <Card className="overflow-x-auto p-0" role="region" aria-label="What each role can do" tabIndex={0}>
          <table className="w-full text-sm">
            <caption className="px-4 pt-3 text-left font-medium">What each role can do</caption>
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Right</th>
                {roleList.built_in.map((r) => (
                  <th key={r.name} className="px-3 py-2 text-center font-medium">
                    {roleLabel(r.name)}
                  </th>
                ))}
              </tr>
            </thead>
            {RIGHT_GROUPS.map((g) => (
              <tbody key={g.title} className="divide-y divide-border">
                <tr>
                  <th colSpan={roleList.built_in.length + 1} className="px-4 pt-3 pb-1 text-left text-[13px] font-medium text-fg-muted">
                    {g.title}
                  </th>
                </tr>
                {g.rights.map((right) => (
                  <tr key={right.key}>
                    <td className="px-4 py-1.5">
                      {right.label}
                      {grantable.has(right.key) ? null : (
                        <>
                          {" "}
                          <Badge tone="warning">Super Admin only</Badge>
                        </>
                      )}
                    </td>
                    {roleList.built_in.map((r) => {
                      const has = r.permissions.includes(right.key);
                      return (
                        <td key={r.name} className="px-3 py-1.5 text-center">
                          <span aria-hidden="true">{has ? "✓" : "–"}</span>
                          <span className="sr-only">{has ? "Yes" : "No"}</span>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
        </Card>
        <p className="text-[13px] text-fg-muted">
          {ROLES.map((r) => `${r.label}: ${r.hint}`).join(" ")}
        </p>

        <Card role="region" aria-label="Your own roles" className="flex flex-col gap-3">
          <h2 className="font-medium">Your own roles</h2>
          {active.length === 0 ? (
            <EmptyState title="No roles of your own yet">
              {canManage ? "Make one below, for example “Content writer” with only the content rights." : "Super Admins and admins make roles."}
            </EmptyState>
          ) : (
            <ul className="flex flex-col gap-3">
              {active.map((r) => {
                const count = holders(r.id);
                const editable = canManage && canGive(r.permissions, rights);
                return (
                  <li key={r.id} aria-label={r.name} className="flex flex-col gap-2 rounded-md border border-border p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{r.name}</span>
                      <Badge tone="neutral">{count === 1 ? "1 person" : `${count} people`}</Badge>
                      {r.privileged ? <Badge tone="info">Needs your second factor to give</Badge> : null}
                    </div>
                    <p className="text-[13px] text-fg-muted">{r.permissions.map(rightLabel).join(" · ")}</p>
                    {editable ? (
                      <div className="flex flex-col items-start gap-2">
                        <Disclosure label="Change this role" openLabel="Close" keepMounted>
                          <ActionForm
                            action={saveRole.bind(null, org, brand, r.id)}
                            submitLabel="Save role"
                            className="mt-2 flex flex-col gap-3"
                          >
                            <Field id={`name-${r.id}`} label="Name">
                              <Input id={`name-${r.id}`} name="name" defaultValue={r.name} maxLength={80} required />
                            </Field>
                            {rightsPicker(r.permissions, r.id)}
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
                          <p className="text-[13px] text-fg-muted">To retire it, give its people another role first.</p>
                        )}
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
          {retired.length > 0 ? (
            <p className="text-[13px] text-fg-muted">Retired: {retired.map((r) => r.name).join(", ")}</p>
          ) : null}
        </Card>

        {canManage ? (
          <Card role="region" aria-label="Make a role" className="flex flex-col gap-3">
            <h2 className="font-medium">Make a role</h2>
            <p className="text-[13px] text-fg-muted">
              Tick the rights it gives. You can only give rights you have yourself, and some rights stay with the Super
              Admin. A role that can approve or manage people asks you to confirm it&apos;s you with your second factor.
            </p>
            <ActionForm action={createRole.bind(null, org, brand)} submitLabel="Make role" resetOnSuccess>
              <Field id="role-name" label="Name">
                <Input id="role-name" name="name" maxLength={80} required placeholder="Content writer" autoComplete="off" />
              </Field>
              {rightsPicker(["org.read", "brand.read", "company.read"], "new")}
            </ActionForm>
          </Card>
        ) : (
          <p className="text-[13px] text-fg-muted">Only Super Admins and admins can make or change roles.</p>
        )}
      </div>
    </>
  );
}

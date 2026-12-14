import { isProblem } from "@mos/api-client";
import { Badge, Button, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import { redirect } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { ADMIN_SIGN_IN, adminApi } from "@/lib/admin";
import {
  ADMIN_MESSAGES,
  TENANT_STATUS,
  filterTenants,
  nextChange,
  parseFilter,
  sizeLine,
  statusCounts,
} from "@/lib/tenants";

import { changeTenant } from "./actions";

export const dynamic = "force-dynamic";

const when = (iso: string) =>
  new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

export default async function PlatformAdmin({
  searchParams,
}: {
  searchParams: Promise<{ status?: string; q?: string }>;
}) {
  const { status, q = "" } = await searchParams;
  const client = await adminApi();
  const { data: tenants, error, response } = await client.GET("/admin/v1/tenants");
  if (response.status === 401) redirect(ADMIN_SIGN_IN);
  if (tenants === undefined) {
    // The admin API's errors are RFC 9457 problems, not in its OpenAPI responses.
    const problem: unknown = error;
    const code = isProblem(problem) ? problem.code : "";
    return (
      <main className="mx-auto mt-16 max-w-md px-4">
        <InlineAlert tone="danger" title={ADMIN_MESSAGES[code] ?? "The admin API did not answer. Try again."}>
          {code === "not_platform_admin" ? (
            <p>Sign out of admin and sign in with an operator account. Organization roles do not count here.</p>
          ) : null}
        </InlineAlert>
      </main>
    );
  }
  const filter = parseFilter(status);
  const counts = statusCounts(tenants);
  const shown = filterTenants(tenants, filter, q);
  return (
    <main className="mx-auto max-w-6xl px-4 py-8">
      <PageHeader
        title="Organizations"
        description="Every organization on the platform. Suspending one shuts its members out and stops the Action Gateway from allowing anything for it; resuming restores access. Both are recorded in the organization's audit log with your reason."
      />
      <form method="get" className="mb-4 flex flex-wrap items-end gap-3" role="search" aria-label="Find organizations">
        <Field id="q" label="Name or ID">
          <Input id="q" name="q" defaultValue={q} />
        </Field>
        <Field id="status" label="Status">
          <Select id="status" name="status" defaultValue={filter}>
            <option value="all">All ({counts.all})</option>
            <option value="active">Active ({counts.active})</option>
            <option value="suspended">Suspended ({counts.suspended})</option>
            <option value="deleted">Deleted ({counts.deleted})</option>
          </Select>
        </Field>
        <Button type="submit" variant="secondary">
          Show
        </Button>
      </form>
      <Card className="overflow-x-auto p-0" role="region" aria-label="Organizations">
        {shown.length === 0 ? (
          <div className="p-4">
            <EmptyState title={tenants.length === 0 ? "No organizations yet." : "No organization matches."} />
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-[13px] text-fg-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Organization</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium">Size</th>
                <th className="px-4 py-2 font-medium">Suspend or resume</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {shown.map((t) => {
                const change = nextChange(t.status);
                return (
                  <tr key={t.id} aria-label={t.name} className="align-top">
                    <td className="px-4 py-3">
                      <p className="font-medium">{t.name}</p>
                      <p className="break-all text-[12px] text-fg-muted">{t.id}</p>
                      <p className="text-[13px] text-fg-muted">Since {when(t.created_at)}</p>
                    </td>
                    <td className="px-4 py-3">
                      <Badge tone={TENANT_STATUS[t.status].tone}>{TENANT_STATUS[t.status].label}</Badge>
                      {t.purge_after ? (
                        <p className="mt-1 text-[13px] text-warning">Deletion scheduled: purged {when(t.purge_after)}</p>
                      ) : null}
                    </td>
                    <td className="px-4 py-3 text-fg-muted">
                      <p>{sizeLine(t)}</p>
                      {t.data_realm === "demo" ? <Badge tone="info">Demo data</Badge> : null}
                    </td>
                    <td className="min-w-72 px-4 py-3">
                      {change ? (
                        <ActionForm
                          action={changeTenant.bind(null, t.id, change)}
                          submitLabel={change === "suspend" ? "Suspend" : "Resume"}
                          pendingLabel={change === "suspend" ? "Suspending…" : "Resuming…"}
                          variant={change === "suspend" ? "danger" : "secondary"}
                          className="flex flex-col gap-2"
                        >
                          <Field id={`reason-${t.id}`} label={`Reason to ${change} ${t.name}`}>
                            <Input id={`reason-${t.id}`} name="reason" minLength={3} maxLength={500} required />
                          </Field>
                        </ActionForm>
                      ) : (
                        <span className="text-[13px] text-fg-muted">Deleted organizations cannot change.</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </main>
  );
}

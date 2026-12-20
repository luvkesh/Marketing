import { Badge, Button, Card, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Term } from "@mos/ui";
import { ShieldCheck } from "lucide-react";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { BEHAVIOUR_LABEL, LEVELS, levelLabel, readProposal, scopeLabel, whereLabel } from "@/lib/autonomy";
import { actionName, departmentName } from "@/lib/names";
import { problemState } from "@/lib/form";

import { saveLevel } from "./actions";
import { brandTimeZone } from "@/lib/brand-time";
import { dateOnly } from "@/lib/when";

const MANAGERS = ["owner", "admin"];

/** A level in plain words, with its number and policy name one hover away. */
function Level({ level }: { level: number }) {
  const l = LEVELS[level];
  if (!l) return <>Level {level}</>;
  return (
    <Term term={l.term} explanation={l.description}>
      {l.name}
    </Term>
  );
}

type Search = {
  preview?: string;
  level?: string;
  scope?: string;
  department?: string;
  channel?: string;
  action_type?: string;
  saved?: string;
  changed?: string;
};

export default async function Autonomy({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Search>;
}) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const when = (iso: string) => dateOnly(iso, zone);
  const search = await searchParams;
  const base = `/o/${org}/b/${brand}/autonomy`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [me, overview, actionTypes, brands] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/governance/autonomy", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/governance/action-types", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, base)),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canManage = MANAGERS.includes(role);
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const departments = [...new Set(actionTypes.flatMap((a) => a.departments))].sort();
  const delegable = actionTypes.filter((a) => !a.always_human);
  const proposal = canManage ? readProposal(search) : null;
  const scope =
    proposal && !("problem" in proposal)
      ? {
          level: proposal.level,
          brand_id: proposal.scope === "brand" ? brand : null,
          department: proposal.department,
          channel: proposal.channel,
          action_type: proposal.actionType,
        }
      : null;
  const preview = scope
    ? await client
        .POST("/api/v1/orgs/{org_id}/governance/autonomy/preview", { ...orgPath, body: scope })
        .then((r) => (r.error ? { problem: r.error } : { found: r.data }))
    : null;

  return (
    <>
      <PageHeader
        title="AI permissions"
        description={`How much the AI may do on its own: for a brand, a department, a channel or one kind of action. Where you set nothing, it is at ${levelLabel(overview.default_level)}. For anything public or to do with money, the most careful setting that applies wins.`}
      />
      {search.saved ? (
        <div className="mb-4">
          <InlineAlert
            tone="success"
            title={
              search.changed === "0"
                ? `Already at ${levelLabel(Number(search.saved))}: nothing changed.`
                : `Saved: ${levelLabel(Number(search.saved))}.`
            }
          />
        </div>
      ) : null}
      <div className="grid gap-6 xl:grid-cols-[1fr_24rem]">
        <div className="flex flex-col gap-4">
          {preview ? (
            <Card role="region" aria-label="Preview" className="flex flex-col gap-4">
              <h2 className="font-medium">Preview: {scope ? levelLabel(scope.level) : ""}</h2>
              <p className="text-[13px] text-fg-muted">Nothing is saved until you confirm below.</p>
              {"problem" in preview ? (
                <InlineAlert tone="danger" title={problemState(preview.problem).error ?? "This change cannot be previewed."} />
              ) : (
                <>
                  <p className="text-sm text-fg-muted">
                    {scope ? scopeLabel(scope, brandName) : ""}
                    {preview.found.current_level !== null ? ` · ${levelLabel(preview.found.current_level)} today` : ""}
                  </p>
                  {preview.found.changes.length === 0 ? (
                    <InlineAlert tone="info" title="Nothing would change.">
                      Other settings already decide these actions, so the AI would work exactly as it does now.
                    </InlineAlert>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                          <tr>
                            <th className="py-2 pr-3 font-medium">Where</th>
                            <th className="py-2 pr-3 font-medium">Action</th>
                            <th className="py-2 pr-3 font-medium">Now</th>
                            <th className="py-2 pr-3 font-medium">After</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border">
                          {preview.found.changes.map((c) => (
                            <tr key={`${c.brand_id}-${c.department}-${c.channel}-${c.action_type}`}>
                              <td className="py-2 pr-3">
                                {whereLabel(c, brandName, overview.settings)}
                              </td>
                              <td className="py-2 pr-3">
                                {actionName(c.action_type)}
                                <span className="block font-mono text-[11px] text-fg-muted">{c.action_type}</span>
                              </td>
                              <td className="py-2 pr-3">
                                {BEHAVIOUR_LABEL[c.before_behaviour]} (L{c.before})
                              </td>
                              <td className="py-2 pr-3">
                                <span className="flex flex-wrap items-center gap-2">
                                  {BEHAVIOUR_LABEL[c.after_behaviour]} (L{c.after})
                                  {c.unlocks ? <Badge tone="warning">Unlocks</Badge> : null}
                                </span>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {scope ? (
                    <ActionForm
                      action={saveLevel.bind(null, org, brand)}
                      submitLabel={
                        preview.found.raises ? `Raise to ${levelLabel(scope.level)}` : `Change to ${levelLabel(scope.level)}`
                      }
                    >
                      <input type="hidden" name="level" value={scope.level} />
                      <input type="hidden" name="brand_id" value={scope.brand_id ?? ""} />
                      <input type="hidden" name="department" value={scope.department ?? ""} />
                      <input type="hidden" name="channel" value={scope.channel ?? ""} />
                      <input type="hidden" name="action_type" value={scope.action_type ?? ""} />
                      <input type="hidden" name="preview_hash" value={preview.found.preview_hash} />
                      <input type="hidden" name="raises" value={preview.found.raises ? "1" : "0"} />
                      <Field id="reason" label="Reason" hint="Kept with the change, so the team knows why.">
                        <Input id="reason" name="reason" required minLength={3} maxLength={500} />
                      </Field>
                      {preview.found.raises ? (
                        <label className="flex items-start gap-2 text-sm">
                          <input type="checkbox" name="acknowledge" className="mt-1" required />
                          <span>
                            I have read what this unlocks: the AI will do these actions with less checking by a person.
                            Raising also asks me to confirm it&apos;s me with my sign-in code.
                          </span>
                        </label>
                      ) : null}
                    </ActionForm>
                  ) : null}
                </>
              )}
            </Card>
          ) : null}
          {proposal && "problem" in proposal ? <InlineAlert tone="warning" title={proposal.problem} /> : null}
          <Card role="region" aria-label="Current levels" className="overflow-x-auto p-0">
            <h2 className="px-4 pt-4 font-medium">Current levels</h2>
            {overview.settings.length === 0 ? (
              <EmptyState
                icon={ShieldCheck}
                title={`Nothing set yet: the AI is at ${levelLabel(overview.default_level)} everywhere`}
              >
                Change a level when you are ready to let it do more.
              </EmptyState>
            ) : (
              <table className="mt-3 w-full text-sm">
                <thead className="border-y border-border text-left text-[13px] text-fg-muted">
                  <tr>
                    <th className="px-4 py-2 font-medium">Applies to</th>
                    <th className="px-4 py-2 font-medium">Level</th>
                    <th className="px-4 py-2 font-medium">Reason</th>
                    <th className="px-4 py-2 font-medium">Since</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {overview.settings.map((s) => (
                    <tr key={s.id}>
                      <td className="px-4 py-2">{scopeLabel(s, brandName)}</td>
                      <td className="px-4 py-2 whitespace-nowrap">
                        <Level level={s.level} /> (L{s.level})
                      </td>
                      <td className="px-4 py-2 text-fg-muted">{s.reason ?? ""}</td>
                      <td className="px-4 py-2 whitespace-nowrap">{when(s.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </div>
        <div className="flex flex-col gap-4">
          {canManage ? (
            <Card>
              <h2 className="mb-1 font-medium">Change a level</h2>
              <p className="mb-3 text-[13px] text-fg-muted">
                You see exactly what changes before anything is saved.
              </p>
              <form method="get" action={base} className="flex flex-col gap-3">
                <input type="hidden" name="preview" value="1" />
                <Field id="scope" label="Applies to">
                  <Select id="scope" name="scope" defaultValue={proposal && !("problem" in proposal) ? proposal.scope : "brand"}>
                    <option value="brand">This brand ({brandName(brand) ?? "current"})</option>
                    <option value="organization">All brands</option>
                  </Select>
                </Field>
                <Field id="department" label="Department">
                  <Select id="department" name="department" defaultValue={scope?.department ?? ""}>
                    <option value="">Every department</option>
                    {departments.map((d) => (
                      <option key={d} value={d}>
                        {departmentName(d)}
                      </option>
                    ))}
                  </Select>
                </Field>
                <details
                  open={Boolean(scope?.channel || scope?.action_type)}
                  className="group rounded-md border border-border p-3"
                >
                  <summary className="cursor-pointer text-sm font-medium text-accent">
                    Only one channel or kind of action (optional)
                  </summary>
                  <div className="mt-3 flex flex-col gap-3">
                    <Field id="channel" label="Channel" hint="For example instagram. Empty means every channel.">
                      <Input id="channel" name="channel" defaultValue={scope?.channel ?? ""} />
                    </Field>
                    <Field id="action_type" label="Action">
                      <Select id="action_type" name="action_type" defaultValue={scope?.action_type ?? ""}>
                        <option value="">Every action</option>
                        {delegable.map((a) => (
                          <option key={a.key} value={a.key}>
                            {actionName(a.key)}
                          </option>
                        ))}
                      </Select>
                    </Field>
                  </div>
                </details>
                <Field id="level" label="Level">
                  <Select id="level" name="level" defaultValue={String(scope?.level ?? 2)}>
                    {[1, 2, 3, 4, 5].map((n) => (
                      <option key={n} value={n}>
                        {levelLabel(n)}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Button type="submit" variant="secondary">
                  Preview
                </Button>
                <p className="text-[12px] text-fg-muted">Preview shows what changes. Nothing is saved yet.</p>
              </form>
            </Card>
          ) : null}
          <Card role="region" aria-label="Levels">
            <h2 className="mb-3 font-medium">What each level means</h2>
            <dl className="flex flex-col gap-2 text-sm">
              {[1, 2, 3, 4, 5].map((n) => (
                <div key={n} className="flex gap-3">
                  <dt className="w-8 shrink-0 font-mono text-[12px] leading-5 text-fg-muted">L{n}</dt>
                  <dd>
                    <span className="font-medium">{LEVELS[n]!.name}</span>
                    <span className="block text-[13px] text-fg-muted">{LEVELS[n]!.description}</span>
                  </dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-[13px] text-fg-muted">
              Always a person, at every level: {actionTypes.filter((a) => a.always_human).map((a) => actionName(a.key)).join(", ") || "none"},
              and changing these controls.
            </p>
          </Card>
        </div>
      </div>
    </>
  );
}

import { Badge, Button, Card, Disclosure, EmptyState, Field, InlineAlert, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { ListChecks } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { defaultCurrency } from "@/lib/preferences-server";
import { actionName, departmentName } from "@/lib/names";
import {
  CONDITION_KINDS,
  CONDITIONS,
  conditionLabel,
  DAYS,
  EFFECTS,
  isKind,
  many,
  MODES,
  one,
  readDraft,
  ruleValues,
  scopeLabel,
  type Search,
} from "@/lib/policies";

import { removeRule, saveRule, setRuleMode } from "./actions";

const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });
const day = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" });
const DECISION_WORDS: Record<string, string> = { allow: "went ahead", needs_approval: "asked for approval", deny: "stopped" };

export default async function PolicyRules({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<Search>;
}) {
  const { org, brand } = await params;
  const search = await searchParams;
  const base = `/o/${org}/b/${brand}/policies`;
  const client = await api(base);
  const orgPath = { params: { path: { org_id: org } } };
  const [view, brands, members, actionTypes, decisions, currency] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/governance/policies", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/members", orgPath).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/governance/action-types", orgPath).then((r) => data(r, base)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/action-requests", {
        params: { path: { org_id: org, brand_id: brand }, query: { limit: 100 } },
      })
      .then((r) => data(r, base)),
    defaultCurrency(client, org),
  ]);
  const brandName = (id: string) => brands.find((b) => b.id === id)?.name;
  const person = (id: string) => {
    const m = members.find((x) => x.user_id === id);
    return m ? (m.name ?? m.email) : "A former member";
  };
  const departments = [...new Set(actionTypes.flatMap((a) => a.departments))].sort();
  const rules = view.current?.rules ?? [];
  const version = view.current?.version ?? 0;
  const trials = decisions.filter((d) => d.policy_dry_run.length > 0).slice(0, 10);
  const onTrial = rules.some((r) => r.mode === "dry_run");

  // The editor: choose a check, fill in the rule, review it in words, then save.
  const editId = one(search, "edit");
  const editing = rules.find((r) => r.id === editId);
  const choosing = one(search, "choose") === "1";
  const asked = choosing ? "" : one(search, "kind") || editing?.when.kind || "";
  const kind = isKind(asked) ? asked : null;
  const open = view.can_change && (one(search, "add") === "1" || choosing || editing !== undefined || kind !== null);
  const filled = search.description !== undefined;
  const values: Search = filled ? search : editing ? { ...ruleValues(editing), kind: kind ?? editing.when.kind } : {};
  const draft =
    view.can_change && kind && one(search, "review") === "1"
      ? readDraft(search, { taken: rules.map((r) => r.id), editing })
      : null;
  const value = (key: string, fallback = "") => one(values, key) || fallback;
  const checked = (key: string, item: string) => many(values, key).includes(item);
  const keep = (extra: Record<string, string>) =>
    `${base}?${new URLSearchParams({ ...(editing ? { edit: editing.id } : {}), ...extra }).toString()}`;
  const saved = one(search, "saved");

  const boxes = (name: string, legend: string, items: readonly { value: string; label: string }[]) => (
    <fieldset className="flex flex-col gap-1">
      <legend className="mb-1 text-sm font-medium">{legend}</legend>
      <div className="flex max-h-40 flex-col gap-1 overflow-y-auto rounded-md border border-border p-2">
        {items.map((item) => (
          <label key={item.value} className="flex items-center gap-2 text-[13px]">
            <input type="checkbox" name={name} value={item.value} defaultChecked={checked(name, item.value)} />
            {item.label}
          </label>
        ))}
      </div>
    </fieldset>
  );

  return (
    <>
      <PageHeader
        title="Rules"
        description="Checks every outside action must pass, whether the AI or a person asks: after pauses, roles and AI permissions. When a rule matches, it stops the action or asks a person to approve it. Rules cover every brand unless one names brands."
      />
      {saved ? (
        <div className="mb-4">
          <InlineAlert
            tone="success"
            title={one(search, "changed") === "0" ? "Nothing changed: the rules were already like this." : `Saved as version ${saved}.`}
          />
        </div>
      ) : null}
      {editId && !editing ? (
        <div className="mb-4">
          <InlineAlert tone="warning" title="That rule is not in the current version any more." />
        </div>
      ) : null}
      <div className="grid gap-6 xl:grid-cols-[1fr_26rem]">
        <div className="flex flex-col gap-4">
          {draft && "problem" in draft ? <InlineAlert tone="warning" title={draft.problem} /> : null}
          {draft && "rule" in draft ? (
            <Card role="region" aria-label="Review" className="flex flex-col gap-4">
              <h2 className="font-medium">Review: {draft.rule.description}</h2>
              <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[8rem_1fr]">
                <dt className="text-fg-muted">Checks</dt>
                <dd>{conditionLabel(draft.rule.when)}</dd>
                <dt className="text-fg-muted">Applies to</dt>
                <dd>{scopeLabel(draft.rule.scope, brandName)}</dd>
                <dt className="text-fg-muted">Then</dt>
                <dd>{EFFECTS[draft.rule.effect]}</dd>
                <dt className="text-fg-muted">Mode</dt>
                <dd>
                  {MODES[draft.rule.mode].label}: {MODES[draft.rule.mode].hint}
                </dd>
              </dl>
              <p className="text-[13px] text-fg-muted">
                Saving makes version {version + 1} of the rules, for every brand, and asks you to confirm it&apos;s you
                with your sign-in code.
              </p>
              <ActionForm action={saveRule.bind(null, org, brand)} submitLabel={editing ? "Save changes" : "Save rule"}>
                <input type="hidden" name="rule" value={JSON.stringify(draft.rule)} />
                <input type="hidden" name="version" value={version} />
                <input type="hidden" name="replacing" value={editing?.id ?? ""} />
              </ActionForm>
            </Card>
          ) : null}
          <Card role="region" aria-label="Current rules" className="flex flex-col gap-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="font-medium">Current rules</h2>
              {view.current ? (
                <span className="text-[13px] text-fg-muted">
                  Version {view.current.version}, saved {when(view.current.created_at)} by {person(view.current.created_by)}
                </span>
              ) : null}
            </div>
            {rules.length === 0 ? (
              <EmptyState icon={ListChecks} title="No rules yet">
                Pauses, roles and AI permissions still decide every action.
              </EmptyState>
            ) : (
              <ul className="flex flex-col gap-3">
                {rules.map((r) => (
                  <li key={r.id} aria-label={r.description} className="flex flex-col gap-2 rounded-md border border-border p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{r.description}</span>
                      <Badge tone={r.mode === "dry_run" ? "warning" : "success"}>{MODES[r.mode].label}</Badge>
                      <Badge tone={r.effect === "deny" ? "danger" : "neutral"}>{EFFECTS[r.effect]}</Badge>
                    </div>
                    <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[6rem_1fr]">
                      <dt className="text-fg-muted">Checks</dt>
                      <dd>{conditionLabel(r.when)}</dd>
                      <dt className="text-fg-muted">Applies to</dt>
                      <dd>{scopeLabel(r.scope, brandName)}</dd>
                    </dl>
                    <Disclosure>
                      <dl className="grid gap-x-4 gap-y-1 text-[13px] sm:grid-cols-[10rem_1fr]">
                        <dt className="text-fg-muted">Decisions name it as</dt>
                        <dd className="font-mono text-[12px]">rule:{r.id}</dd>
                        <dt className="text-fg-muted">Mode</dt>
                        <dd>{MODES[r.mode].hint}</dd>
                      </dl>
                    </Disclosure>
                    {view.can_change ? (
                      <div className="flex flex-wrap items-start gap-3">
                        <Link className="py-2 text-sm font-medium underline" href={`${base}?edit=${encodeURIComponent(r.id)}`}>
                          Change
                        </Link>
                        <ActionForm
                          action={setRuleMode.bind(null, org, brand, r.id, version, r.mode === "dry_run" ? "enforce" : "dry_run")}
                          submitLabel={r.mode === "dry_run" ? "Enforce" : "Switch to trial run"}
                          variant="secondary"
                          className="flex flex-col gap-2"
                        />
                        <ActionForm
                          action={removeRule.bind(null, org, brand, r.id, version)}
                          submitLabel="Remove"
                          variant="danger"
                          className="flex flex-col gap-2"
                        />
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </Card>
          {onTrial || trials.length > 0 ? (
            <Card role="region" aria-label="Trial-run results" className="flex flex-col gap-3">
              <h2 className="font-medium">Trial-run results</h2>
              <p className="text-[13px] text-fg-muted">
                Recent requests in {brandName(brand) ?? "this brand"} where a rule on trial run would have acted. Nothing was
                stopped or held because of it.
              </p>
              {trials.length === 0 ? (
                <EmptyState title="No request has matched a trial-run rule yet" />
              ) : (
                <ul className="flex flex-col gap-2 text-sm">
                  {trials.map((d) => (
                    <li key={d.id} className="rounded-md border border-border p-3">
                      <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-muted">
                        <span>{when(d.created_at)}</span>
                        <span className="font-medium text-fg">{actionName(d.action_type)}</span>
                        <span>
                          {departmentName(d.department)}
                          {d.channel ? ` · ${d.channel}` : ""}
                        </span>
                        <span>Decided: {DECISION_WORDS[d.decision] ?? d.decision}</span>
                      </div>
                      <ul className="mt-1 list-disc pl-5">
                        {d.policy_dry_run.map((reason) => (
                          <li key={reason.code}>{reason.message}</li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          ) : null}
          <Disclosure label="Show version history" openLabel="Hide version history">
            <Card role="region" aria-label="Versions" className="overflow-x-auto p-0">
              <h2 className="px-4 pt-4 font-medium">Versions</h2>
              {view.versions.length === 0 ? (
                <EmptyState title="No versions saved yet" />
              ) : (
                <table className="mt-3 w-full text-sm">
                  <thead className="border-y border-border text-left text-[13px] text-fg-muted">
                    <tr>
                      <th className="px-4 py-2 font-medium">Version</th>
                      <th className="px-4 py-2 font-medium">Change</th>
                      <th className="px-4 py-2 font-medium">Rules</th>
                      <th className="px-4 py-2 font-medium">Saved</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {view.versions.map((v) => (
                      <tr key={v.version}>
                        <td className="px-4 py-2 whitespace-nowrap">
                          <Link className="font-medium underline" href={`${base}/versions/${v.version}`}>
                            v{v.version}
                          </Link>{" "}
                          {v.superseded_at === null ? <Badge tone="success">Current</Badge> : null}
                        </td>
                        <td className="px-4 py-2">{v.note ?? ""}</td>
                        <td className="px-4 py-2">{v.rule_count}</td>
                        <td className="px-4 py-2 whitespace-nowrap">
                          {day(v.created_at)}, {person(v.created_by)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          </Disclosure>
        </div>
        <div className="flex flex-col gap-4">
          {view.can_change && !open ? (
            <Card className="flex flex-col gap-3">
              <h2 className="font-medium">Add a rule</h2>
              <p className="text-[13px] text-fg-muted">You see the rule in words before anything is saved.</p>
              <div>
                <Button asChild variant="secondary">
                  <Link href={`${base}?add=1`}>Add a rule</Link>
                </Button>
              </div>
            </Card>
          ) : null}
          {open && kind === null ? (
            <Card role="region" aria-label={editing ? "Change a rule" : "Add a rule"} className="flex flex-col gap-3">
              <h2 className="font-medium">{editing ? `Change “${editing.description}”` : "Add a rule"}</h2>
              <form method="get" action={base} className="flex flex-col gap-3">
                {editing ? <input type="hidden" name="edit" value={editing.id} /> : null}
                <fieldset className="flex flex-col gap-2">
                  <legend className="mb-1 text-sm font-medium">What should the rule check?</legend>
                  {CONDITION_KINDS.map((k, i) => (
                    <label key={k} className="flex items-start gap-2 text-sm">
                      <input
                        type="radio"
                        name="kind"
                        value={k}
                        className="mt-1"
                        defaultChecked={editing ? editing.when.kind === k : i === 0}
                      />
                      <span>
                        <span className="font-medium">{CONDITIONS[k].label}</span>
                        <span className="block text-[13px] text-fg-muted">{CONDITIONS[k].hint}</span>
                      </span>
                    </label>
                  ))}
                </fieldset>
                <div className="flex items-center gap-3">
                  <Button type="submit" variant="secondary">
                    Next
                  </Button>
                  <Link className="text-sm underline" href={base}>
                    Cancel
                  </Link>
                </div>
              </form>
            </Card>
          ) : null}
          {open && kind !== null ? (
            <Card role="region" aria-label={editing ? "Change a rule" : "Add a rule"} className="flex flex-col gap-3">
              <h2 className="font-medium">{editing ? `Change “${editing.description}”` : "Add a rule"}</h2>
              <p className="text-[13px] text-fg-muted">
                Checks: {CONDITIONS[kind].label}.{" "}
                <Link className="underline" href={keep({ choose: "1" })}>
                  Choose another check
                </Link>
              </p>
              <form method="get" action={base} className="flex flex-col gap-3">
                <input type="hidden" name="kind" value={kind} />
                <input type="hidden" name="review" value="1" />
                {editing ? <input type="hidden" name="edit" value={editing.id} /> : null}
                <Field id="description" label="Description" hint="Decisions show this text, so say what the rule protects.">
                  <Input id="description" name="description" required minLength={3} maxLength={300} defaultValue={value("description")} />
                </Field>
                {kind === "contains_terms" ? (
                  <Field id="terms" label="Words or phrases" hint="One per line or separated by commas.">
                    <Textarea id="terms" name="terms" rows={4} required defaultValue={value("terms")} />
                  </Field>
                ) : null}
                {kind === "cost_above" ? (
                  <div className="grid grid-cols-[1fr_6rem] gap-3">
                    <Field id="amount" label="Amount">
                      <Input id="amount" name="amount" inputMode="decimal" required defaultValue={value("amount")} />
                    </Field>
                    <Field id="currency" label="Currency">
                      <Input id="currency" name="currency" required maxLength={3} defaultValue={value("currency", currency)} />
                    </Field>
                  </div>
                ) : null}
                {kind === "outside_hours" ? (
                  <>
                    <div className="grid grid-cols-2 gap-3">
                      <Field id="start" label="Window starts">
                        <Input id="start" name="start" type="time" required defaultValue={value("start", "09:00")} />
                      </Field>
                      <Field id="end" label="Window ends">
                        <Input id="end" name="end" type="time" required defaultValue={value("end", "18:00")} />
                      </Field>
                    </div>
                    <Field id="timezone" label="Time zone" hint="For example Asia/Kolkata.">
                      <Input id="timezone" name="timezone" required defaultValue={value("timezone", "Asia/Kolkata")} />
                    </Field>
                    <fieldset className="flex flex-col gap-1">
                      <legend className="mb-1 text-sm font-medium">Working days</legend>
                      <div className="flex flex-wrap gap-3">
                        {DAYS.map((d) => (
                          <label key={d.value} className="flex items-center gap-1 text-[13px]">
                            <input
                              type="checkbox"
                              name="days"
                              value={d.value}
                              defaultChecked={filled || editing ? checked("days", String(d.value)) : d.value <= 5}
                            />
                            {d.label}
                          </label>
                        ))}
                      </div>
                      <p className="text-[13px] text-fg-muted">On a day not ticked, the whole day is outside the window.</p>
                    </fieldset>
                  </>
                ) : null}
                {kind === "number_above" ? (
                  <>
                    <Field id="path" label="Number in the action" hint="Its name with dots between parts, for example budget.change_percent.">
                      <Input id="path" name="path" required defaultValue={value("path")} />
                    </Field>
                    <Field id="value" label="Limit">
                      <Input id="value" name="value" inputMode="decimal" required defaultValue={value("value")} />
                    </Field>
                  </>
                ) : null}
                <Field id="effect" label="When it matches">
                  <Select id="effect" name="effect" defaultValue={value("effect", "require_approval")}>
                    {Object.entries(EFFECTS).map(([key, label]) => (
                      <option key={key} value={key}>
                        {label}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="mode" label="Mode" hint="Start on trial run to see what the rule would do before it blocks anything.">
                  <Select id="mode" name="mode" defaultValue={value("mode", "dry_run")}>
                    {Object.entries(MODES).map(([key, m]) => (
                      <option key={key} value={key}>
                        {m.label}
                      </option>
                    ))}
                  </Select>
                </Field>
                <details
                  open={["action_types", "departments", "brands"].some((k) => many(values, k).length > 0) || value("channels") !== ""}
                  className="rounded-md border border-border p-3"
                >
                  <summary className="cursor-pointer text-sm font-medium">Limit where it applies (optional)</summary>
                  <div className="mt-3 flex flex-col gap-3">
                    <p className="text-[13px] text-fg-muted">Nothing ticked means every one.</p>
                    {boxes(
                      "action_types",
                      "Actions",
                      actionTypes.map((a) => ({ value: a.key, label: actionName(a.key) })),
                    )}
                    {boxes(
                      "departments",
                      "Departments",
                      departments.map((d) => ({ value: d, label: departmentName(d) })),
                    )}
                    <Field id="channels" label="Channels" hint="Separated by commas, for example instagram, facebook.">
                      <Input id="channels" name="channels" defaultValue={value("channels")} />
                    </Field>
                    {boxes(
                      "brands",
                      "Brands",
                      brands.map((b) => ({ value: b.id, label: b.name })),
                    )}
                  </div>
                </details>
                <div className="flex items-center gap-3">
                  <Button type="submit" variant="secondary">
                    Review
                  </Button>
                  <Link className="text-sm underline" href={base}>
                    Cancel
                  </Link>
                </div>
              </form>
            </Card>
          ) : null}
          <Card role="region" aria-label="How rules work" className="flex flex-col gap-2 text-sm">
            <h2 className="font-medium">How rules work</h2>
            <p className="text-fg-muted">
              Each change saves a new version of all the rules, so every decision records which version it used. When a
              rule cannot tell, for example because a cost is unknown, it counts as matching: the careful choice.
            </p>
            <p className="text-fg-muted">
              {view.can_change
                ? "Saving asks you to confirm it's you with your sign-in code."
                : "You can read the rules. Owners and admins with access to every brand change them."}
            </p>
          </Card>
        </div>
      </div>
    </>
  );
}

import { Badge, Button, Card, Disclosure, Field, InlineAlert, Input, OptionTiles, PageHeader, Segmented, Select } from "@mos/ui";
import { ArrowRight } from "lucide-react";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import { api, data } from "@/lib/api";
import { LEVEL_ART, actionArt, actionBrand } from "@/lib/art";
import {
  BEHAVIOUR_LABEL,
  CHANNEL_SUGGESTIONS,
  LEVELS,
  generalLevel,
  groupChanges,
  levelLabel,
  readProposal,
  scopeLabel,
  whereLabel,
} from "@/lib/autonomy";
import { brandTimeZone } from "@/lib/brand-time";
import { problemState } from "@/lib/form";
import { channelName } from "@/lib/inbox";
import { actionName, departmentName } from "@/lib/names";
import { dateOnly } from "@/lib/when";
import { can, rightsIn, whoCan } from "@/lib/roles";

import { saveLevel } from "./actions";

const LEVEL_NUMBERS = [1, 2, 3, 4, 5] as const;

/** An action with its own picture, or its brand's official logo (WhatsApp). */
function ActionChip({ action }: { action: string }) {
  const brand = actionBrand(action);
  return (
    <span className="inline-flex items-center gap-2 text-sm">
      {brand ? (
        <ChannelLogo channel={brand} size={24} className="shrink-0" />
      ) : (
        <Art name={actionArt(action)} size={24} className="shrink-0" />
      )}
      <span>{actionName(action)}</span>
    </span>
  );
}

/** The level's picture, name and one line, side by side. */
function LevelLine({ level, size = 40 }: { level: number; size?: number }) {
  return (
    <span className="flex min-w-0 items-center gap-3">
      <Art name={LEVEL_ART[level] ?? "bot"} size={size} className="shrink-0" />
      <span className="flex min-w-0 flex-col">
        <span className="font-semibold text-fg">{levelLabel(level)}</span>
        <span className="text-[13px] text-fg-muted">{LEVELS[level]?.description ?? ""}</span>
      </span>
    </span>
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
  const rights = rightsIn(me, org);
  const canManage = can(rights, "autonomy.manage");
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
  const general = generalLevel(overview.settings, brand, overview.default_level);
  const finer = overview.settings.filter(
    (s) => s.department !== null || s.channel !== null || s.action_type !== null || (s.brand_id !== null && s.brand_id !== brand),
  );
  const broadOther = overview.settings.filter((s) => !finer.includes(s));
  const always = actionTypes.filter((a) => a.always_human).map((a) => a.key);
  const fine = Boolean(scope?.department || scope?.channel || scope?.action_type);
  const chosenLevel = scope?.level ?? general.level;
  const preview = scope
    ? await client
        .POST("/api/v1/orgs/{org_id}/governance/autonomy/preview", { ...orgPath, body: scope })
        .then((r) => (r.error ? { problem: r.error } : { found: r.data }))
    : null;

  return (
    <>
      <PageHeader
        title="AI permissions"
        description="How much your AI team does on its own."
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
      <div className="flex max-w-4xl flex-col gap-6">
        <Card role="region" aria-label="Right now" className="flex flex-col gap-4">
          <h2 className="text-[13px] font-medium text-fg-muted">Right now for {brandName(brand) ?? "this brand"}</h2>
          <LevelLine level={general.level} size={56} />
          {finer.length ? <p className="text-[13px] text-fg-muted">Some work has its own choice, listed below.</p> : null}
          <div className="flex flex-col gap-2">
            <h3 className="text-[13px] font-medium text-fg-muted">Always asks you first</h3>
            <ul aria-label="Always asks you first" className="flex flex-wrap gap-x-5 gap-y-2">
              {always.map((key) => (
                <li key={key}>
                  <ActionChip action={key} />
                </li>
              ))}
              <li>
                <span className="inline-flex items-center gap-2 text-sm">
                  <Art name="shield-check" size={24} className="shrink-0" />
                  <span>Change these permissions</span>
                </span>
              </li>
            </ul>
          </div>
        </Card>

        {preview ? (
          <Card role="region" aria-label="Preview" className="flex flex-col gap-4">
            <div className="flex items-center gap-3">
              {scope ? <Art name={LEVEL_ART[scope.level] ?? "bot"} size={40} className="shrink-0" /> : null}
              <div className="flex min-w-0 flex-col">
                <h2 className="font-medium">Check, then save: {scope ? levelLabel(scope.level) : ""}</h2>
                <p className="text-[13px] text-fg-muted">{scope ? scopeLabel(scope, brandName) : ""}</p>
              </div>
            </div>
            {"problem" in preview ? (
              <InlineAlert tone="danger" title={problemState(preview.problem).error ?? "This change cannot be checked."} />
            ) : (
              <>
                {preview.found.changes.length === 0 ? (
                  <InlineAlert tone="info" title="Nothing would change." />
                ) : (
                  <ul aria-label="What changes" className="flex flex-col divide-y divide-border/60">
                    {groupChanges(preview.found.changes, (c) => whereLabel(c, brandName, overview.settings)).map((g) => (
                      <li
                        key={`${g.where}-${g.before}-${g.after}`}
                        data-testid="change-group"
                        className="flex flex-col gap-3 py-3 first:pt-0"
                      >
                        <span className="flex flex-wrap items-center gap-2 text-sm">
                          <span className="text-fg-muted">{BEHAVIOUR_LABEL[g.before]}</span>
                          <ArrowRight aria-label="becomes" className="size-4 text-fg-muted" />
                          <span className="font-medium">{BEHAVIOUR_LABEL[g.after]}</span>
                          {g.unlocks ? <Badge tone="warning">More freedom</Badge> : null}
                          {g.where !== (scope ? scopeLabel(scope, brandName) : "") ? (
                            <span className="text-[13px] text-fg-muted">· {g.where}</span>
                          ) : null}
                        </span>
                        <ul className="grid gap-x-5 gap-y-2 sm:grid-cols-2 lg:grid-cols-3">
                          {g.actions.map((a) => (
                            <li key={a}>
                              <ActionChip action={a} />
                            </li>
                          ))}
                        </ul>
                      </li>
                    ))}
                  </ul>
                )}
                {scope ? (
                  <ActionForm
                    action={saveLevel.bind(null, org, brand)}
                    submitLabel={`Save: ${levelLabel(scope.level)}`}
                  >
                    <input type="hidden" name="level" value={scope.level} />
                    <input type="hidden" name="brand_id" value={scope.brand_id ?? ""} />
                    <input type="hidden" name="department" value={scope.department ?? ""} />
                    <input type="hidden" name="channel" value={scope.channel ?? ""} />
                    <input type="hidden" name="action_type" value={scope.action_type ?? ""} />
                    <input type="hidden" name="preview_hash" value={preview.found.preview_hash} />
                    <input type="hidden" name="raises" value={preview.found.raises ? "1" : "0"} />
                    <Field id="reason" label="Why the change?">
                      <Input id="reason" name="reason" required minLength={3} maxLength={500} />
                    </Field>
                    {preview.found.raises ? (
                      <label className="flex items-start gap-2 text-sm">
                        <input type="checkbox" name="acknowledge" className="mt-1" required />
                        <span>
                          I understand: less checking by a person. I&apos;ll confirm with my sign-in code.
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

        {canManage ? (
          <section aria-labelledby="change-title" className="flex flex-col gap-4">
            <div>
              <h2 id="change-title" className="text-[17px] font-semibold tracking-tight">
                Change it
              </h2>
              <p className="text-[13px] text-fg-muted">Pick one. You see what changes before anything is saved.</p>
            </div>
            <form method="get" action={base} className="flex flex-col gap-5">
              <input type="hidden" name="preview" value="1" />
              <OptionTiles
                name="level"
                legend="How much may your AI team do on its own?"
                hideLegend
                defaultValue={String(chosenLevel)}
                options={LEVEL_NUMBERS.map((n) => ({
                  value: String(n),
                  label: LEVELS[n]!.name,
                  hint: LEVELS[n]!.description,
                  icon: <Art name={LEVEL_ART[n] ?? "bot"} size={44} />,
                }))}
              />
              <Segmented
                name="scope"
                legend="For"
                defaultValue={proposal && !("problem" in proposal) ? proposal.scope : "brand"}
                options={[
                  { value: "brand", label: `This brand (${brandName(brand) ?? "current"})` },
                  { value: "organization", label: "All brands" },
                ]}
              />
              <Disclosure label="Only for some work (optional)" openLabel="Hide" defaultOpen={fine} keepMounted>
                <div className="mt-3 grid gap-3 sm:grid-cols-3">
                  <Field id="department" label="Kind of work">
                    <Select id="department" name="department" defaultValue={scope?.department ?? ""}>
                      <option value="">All work</option>
                      {departments.map((d) => (
                        <option key={d} value={d}>
                          {departmentName(d)}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field id="channel" label="Channel">
                    <Input id="channel" name="channel" list="channel-list" placeholder="Every channel" defaultValue={scope?.channel ?? ""} />
                    <datalist id="channel-list">
                      {CHANNEL_SUGGESTIONS.map((c) => (
                        <option key={c} value={c}>
                          {channelName(c)}
                        </option>
                      ))}
                    </datalist>
                  </Field>
                  <Field id="action_type" label="One action">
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
              </Disclosure>
              <div className="flex flex-wrap items-center gap-3">
                <Button type="submit">See what changes</Button>
                <span className="text-[12px] text-fg-muted">Nothing is saved yet.</span>
              </div>
            </form>
          </section>
        ) : (
          <p className="text-[13px] text-fg-muted" data-testid="autonomy-who-changes">
            {whoCan("autonomy.manage")} change these permissions.
          </p>
        )}

        {overview.settings.length ? (
          <Card role="region" aria-label="Current levels" className="flex flex-col gap-2">
            <h2 className="font-medium">Your choices so far</h2>
            <ul className="flex flex-col divide-y divide-border/60">
              {[...broadOther, ...finer].map((s) => (
                <li key={s.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2.5 text-sm">
                  <span className="flex min-w-0 items-center gap-3">
                    <Art name={LEVEL_ART[s.level] ?? "bot"} size={32} className="shrink-0" />
                    <span className="flex min-w-0 flex-col">
                      <span className="font-medium">{scopeLabel(s, brandName)}</span>
                      <span className="text-[13px] text-fg-muted">
                        {[s.reason, `since ${when(s.created_at)}`].filter(Boolean).join(" · ")}
                      </span>
                    </span>
                  </span>
                  <span className="font-semibold">{levelLabel(s.level)}</span>
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
      </div>
    </>
  );
}

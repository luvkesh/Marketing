import { randomUUID } from "node:crypto";

import { Badge, Card, Field, Input, Select } from "@mos/ui";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { CopyField } from "@/components/copy-field";
import { FRESHNESS_LABEL, FRESHNESS_TONE, freshnessOf } from "@/lib/freshness";
import { formatMetric } from "@/lib/metrics";
import { dayLabel } from "@/lib/periods";
import { zoneName } from "@/lib/when";
import {
  CANCELLABLE,
  CHANGE_OPEN,
  calendarInput,
  POST_KPI_LABEL,
  RESCHEDULABLE,
  attemptsText,
  changeBadge,
  changeText,
  destinations,
  freeDestinations,
  inZone,
  localInput,
  postCopy,
  postLinkHint,
  postLinkText,
  retryAt,
  postMedia,
  publicationStatus,
  supersededIds,
} from "@/lib/publishing";

import { cancelPublication, changePost, markPosted, reschedulePublication, schedulePublication } from "./actions";

type Publication = components["schemas"]["PublicationOut"];
type AccountPublishing = components["schemas"]["AccountPublishingOut"];
type PostMetrics = components["schemas"]["PostMetricsOut"];
type Changeable = components["schemas"]["ChangeableOut"];
type PostChange = components["schemas"]["PublicationChangeOut"];

/** A published post's changes: the newest one and what can be asked now (backlog 5.3.3). */
export type PostChanges = { can: Changeable | null; latest: PostChange | null };

/** A published post's numbers, each with its classification, and where they came from. */
function PostNumbers({ metrics, timeZone }: { metrics: PostMetrics; timeZone: string }) {
  const run = metrics.runs[metrics.runs.length - 1];
  // The account's freshness says nothing until this post itself has been read.
  const freshness = metrics.source && run ? freshnessOf(metrics.source.freshness) : null;
  return (
    <section className="flex flex-col gap-1 rounded-md border border-border p-2" data-testid="post-numbers">
      <div className="flex flex-wrap items-center gap-1">
        <span className="font-medium">
          {metrics.as_of ? `Numbers as of ${dayLabel(metrics.as_of)}` : "Numbers"}
        </span>
        {freshness ? (
          <Badge tone={FRESHNESS_TONE[freshness]}>{FRESHNESS_LABEL[freshness]}</Badge>
        ) : (
          <Badge tone="neutral">Not read yet</Badge>
        )}
        {metrics.source?.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
      </div>
      <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5">
        {metrics.values.map((v) => (
          <div key={v.kpi} className="contents" data-testid={`post-${v.kpi}`}>
            <dt className="text-fg-muted">{POST_KPI_LABEL[v.kpi] ?? v.kpi}</dt>
            <dd className="text-right tabular-nums">
              {v.status === "ok" && v.value !== null ? (
                <>
                  {formatMetric(v.value, v.unit, v.currency ?? null)}{" "}
                  <span className="text-fg-muted">({v.classification})</span>
                </>
              ) : (
                <span className="text-fg-muted">Not available</span>
              )}
            </dd>
            {v.status !== "ok" && v.reason ? (
              <dd className="col-span-2 text-[0.75rem] text-fg-muted">{v.reason}</dd>
            ) : null}
          </div>
        ))}
      </dl>
      {run ? (
        <p className="text-[0.75rem] text-fg-muted">
          From the platform&apos;s response read {inZone(run.started_at, timeZone)}, stored unchanged (SHA-256{" "}
          <span className="font-mono">{run.raw_sha256?.slice(0, 12) ?? "not stored"}</span>).
        </p>
      ) : null}
    </section>
  );
}

/** What a person posts by hand (assisted mode): when, the copy field by field to paste, and
 * the media to download, exactly as approved. */
function PostByHand({
  org,
  brand,
  publication,
  timeZone,
}: {
  org: string;
  brand: string;
  publication: Publication;
  timeZone: string;
}) {
  const copy = postCopy(publication.content);
  const media = postMedia(publication.content);
  return (
    <section className="flex flex-col gap-2 rounded-md border border-border p-2" data-testid="post-by-hand">
      <h3 className="font-medium">What to post</h3>
      <p className="text-fg-muted">
        Post at {inZone(publication.scheduled_at, timeZone)}, as approved. Then give the post&apos;s link below.
      </p>
      {copy.map((c) => (
        <CopyField key={c.field} label={fieldName(c.field)} value={c.text} multiline />
      ))}
      {media.length ? (
        <ul className="flex flex-col gap-1" aria-label="Pictures to post">
          {media.map((m, i) => (
            <li key={m.id}>
              <a
                className="text-accent hover:underline"
                href={`/o/${org}/b/${brand}/assets/versions/${m.id}/file`}
                download
                data-testid="post-media"
              >
                Download media {i + 1}
                {m.mime ? ` (${m.mime})` : ""}
              </a>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-fg-muted">No pictures: text only.</p>
      )}
    </section>
  );
}

/** Editing or deleting a post published by API: the newest change and, when none is on its
 * way, the changes that can be asked for. Both go through the Action Gateway. */
function ChangePost({
  org,
  brand,
  adaptationId,
  publication,
  changes,
  versionOf,
  canPublish,
}: {
  org: string;
  brand: string;
  adaptationId: string;
  publication: Publication;
  changes: PostChanges;
  versionOf: Record<string, number>;
  canPublish: boolean;
}) {
  const { can, latest } = changes;
  const open = latest !== null && CHANGE_OPEN.has(latest.status);
  const line = latest ? changeText(latest, latest.adaptation_id ? (versionOf[latest.adaptation_id] ?? null) : null) : null;
  const showLatest = line !== null && (open || latest?.status === "failed" || publication.status === "deleted" || latest?.kind === "edit");
  const asking = canPublish && can !== null && !open && publication.status === "published";
  if (!showLatest && !asking) return null;
  return (
    <section className="flex flex-col gap-2" data-testid="post-changes">
      {showLatest && line ? (
        <span className="flex items-center gap-1" data-testid="post-change">
          {latest ? <Badge tone={changeBadge(latest).tone}>{changeBadge(latest).label}</Badge> : null}
          <span>{line.text}</span>
        </span>
      ) : null}
      {asking && can ? (
        <>
          {can.edit && can.edit_version ? (
            <ActionForm
              action={changePost.bind(null, org, brand, adaptationId, publication.id, "edit", randomUUID())}
              submitLabel={`Update the post to version ${can.edit_version.version}`}
              variant="secondary"
            >
              <p className="text-[0.75rem] text-fg-muted">
                Sends v{can.edit_version.version}&apos;s approved text to the live post; the media stay as they are.
              </p>
            </ActionForm>
          ) : can.edit_reason ? (
            <span className="text-[0.75rem] text-fg-muted" data-testid="edit-reason">
              {can.edit_reason}
            </span>
          ) : null}
          {can.delete ? (
            <ActionForm
              action={changePost.bind(null, org, brand, adaptationId, publication.id, "delete", randomUUID())}
              submitLabel="Delete the post"
              variant="danger"
            >
              <label className="flex items-start gap-2 text-[0.8125rem]">
                <input type="checkbox" name="confirm" className="mt-1" required />
                <span>Take this post down from the platform. Its comments and numbers stay here.</span>
              </label>
            </ActionForm>
          ) : (
            <span className="text-[0.75rem] text-fg-muted">{can.delete_reason}</span>
          )}
        </>
      ) : null}
    </section>
  );
}

function fieldName(field: string): string {
  const name = field.replaceAll("_", " ");
  return name.charAt(0).toUpperCase() + name.slice(1);
}

/** Where an approved adaptation goes out, when, and what became of it (backlog 5.4.7). */
export function PublishingPanel({
  org,
  brand,
  adaptation,
  publications,
  accounts,
  metrics,
  changes,
  versionOf,
  olderLive = [],
  timeZone,
  calendarAt = null,
  canPublish,
}: {
  org: string;
  brand: string;
  adaptation: { id: string; channel: string; format: string; status: string };
  publications: Publication[];
  accounts: AccountPublishing[];
  /** Numbers of the published ones, by publication id. */
  metrics: Record<string, PostMetrics>;
  /** Changes of the posts published by API, by publication id. */
  changes: Record<string, PostChanges>;
  /** Version numbers of this adaptation's versions, by id. */
  versionOf: Record<string, number>;
  /** Published posts that still show an older version of this adaptation. */
  olderLive?: { id: string; adaptation_id: string; version: number }[];
  timeZone: string;
  /** The calendar entry's time, which an empty "When" means. */
  calendarAt?: string | null;
  canPublish: boolean;
}) {
  // Only places it is not already going out to; with none left, the form gives way to a line.
  const choices = freeDestinations(destinations(accounts, adaptation.channel, adaptation.format), publications);
  const accountName = new Map(accounts.map((a) => [a.account_id, a.display_name]));
  const replaced = supersededIds(publications);
  return (
    <Card className="flex flex-col gap-3" data-testid="publishing">
      <h2 className="font-medium">Publishing</h2>
      {publications.length === 0 ? <p className="text-[0.8125rem] text-fg-muted">Not scheduled anywhere yet.</p> : null}
      {olderLive.map((o) => (
        <p key={o.id} className="text-[0.8125rem]" data-testid="older-live">
          A post still shows v{o.version}.{" "}
          <a className="text-accent hover:underline" href={`/o/${org}/b/${brand}/studio/adaptations/${o.adaptation_id}`}>
            Open v{o.version} to update it to this version or delete it
          </a>
          .
        </p>
      ))}
      <ul className="flex flex-col gap-3">
        {publications.map((p) => {
          const status = publicationStatus(p.status);
          const where = p.integration_account_id
            ? (accountName.get(p.integration_account_id) ?? "A connected account")
            : "By hand";
          return (
            <li key={p.id} className="flex flex-col gap-2 border-t border-border pt-3 text-[0.8125rem]" data-testid="publication">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{where}</span>
                <span className="flex items-center gap-1">
                  {p.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                  <Badge tone={status.tone}>{status.label}</Badge>
                </span>
              </div>
              <span className="text-fg-muted">
                {p.status === "published" || p.status === "posted_by_person"
                  ? `Posted ${p.published_at ? inZone(p.published_at, timeZone) : ""}`
                  : inZone(p.scheduled_at, timeZone)}
              </span>
              {p.mode === "assisted" && p.mode_reason && p.status === "awaiting_person" ? (
                <span className="text-fg-muted">{p.mode_reason}</span>
              ) : null}
              {attemptsText(p) ? (
                <span className="text-fg-muted" data-testid="publication-attempts">
                  {attemptsText(p)}
                </span>
              ) : null}
              {p.status === "awaiting_person" ? (
                <PostByHand org={org} brand={brand} publication={p} timeZone={timeZone} />
              ) : null}
              {metrics[p.id] ? <PostNumbers metrics={metrics[p.id]!} timeZone={timeZone} /> : null}
              {p.reason ? <span data-testid="publication-reason">{p.reason}</span> : null}
              {p.url && p.status !== "deleted" ? (
                <a className="text-accent hover:underline" href={p.url} target="_blank" rel="noreferrer">
                  {postLinkText(p.status)}
                </a>
              ) : null}
              {changes[p.id] ? (
                <ChangePost
                  org={org}
                  brand={brand}
                  adaptationId={adaptation.id}
                  publication={p}
                  changes={changes[p.id]!}
                  versionOf={versionOf}
                  canPublish={canPublish}
                />
              ) : null}
              {canPublish && p.status === "awaiting_person" ? (
                <ActionForm
                  action={markPosted.bind(null, org, brand, adaptation.id, p.id)}
                  submitLabel="Mark as posted"
                >
                  <Field id={`url-${p.id}`} label="Link to the post" hint={postLinkHint(p.channel)}>
                    <Input id={`url-${p.id}`} name="url" type="url" required placeholder="https://" />
                  </Field>
                </ActionForm>
              ) : null}
              {canPublish && RESCHEDULABLE.has(p.status) ? (
                <ActionForm
                  action={reschedulePublication.bind(null, org, brand, adaptation.id, p.id, timeZone)}
                  submitLabel={p.status === "held" ? "Try again at" : "Move"}
                  variant="secondary"
                >
                  <Field id={`when-${p.id}`} label={`New time (${zoneName(timeZone)})`}>
                    <Input
                      id={`when-${p.id}`}
                      name="scheduled_local"
                      type="datetime-local"
                      required
                      defaultValue={localInput(p.scheduled_at, timeZone)}
                    />
                  </Field>
                </ActionForm>
              ) : null}
              {replaced.has(p.id) ? <span className="text-fg-muted">Scheduled again since.</span> : null}
              {canPublish && p.status === "failed" && !replaced.has(p.id) && adaptation.status === "approved" ? (
                <ActionForm
                  action={schedulePublication.bind(null, org, brand, adaptation.id, timeZone, randomUUID())}
                  submitLabel="Try again at"
                  variant="secondary"
                >
                  <input type="hidden" name="integration_account_id" value={p.integration_account_id ?? ""} />
                  <Field id={`again-${p.id}`} label={`New time (${zoneName(timeZone)})`}>
                    <Input
                      id={`again-${p.id}`}
                      name="scheduled_local"
                      type="datetime-local"
                      required
                      defaultValue={retryAt(new Date(), timeZone)}
                    />
                  </Field>
                </ActionForm>
              ) : null}
              {canPublish && CANCELLABLE.has(p.status) ? (
                <ActionForm
                  action={cancelPublication.bind(null, org, brand, adaptation.id, p.id)}
                  submitLabel="Cancel"
                  variant="secondary"
                />
              ) : null}
            </li>
          );
        })}
      </ul>
      {canPublish && adaptation.status === "approved" && choices.length === 0 ? (
        <p className="border-t border-border pt-3 text-[0.8125rem] text-fg-muted" data-testid="schedule-taken">
          Already scheduled everywhere it can go. Cancel one above to schedule it again.
        </p>
      ) : null}
      {canPublish && adaptation.status === "approved" && choices.length > 0 ? (
        <ActionForm
          action={schedulePublication.bind(null, org, brand, adaptation.id, timeZone, randomUUID())}
          submitLabel="Schedule"
          className="flex flex-col gap-4 border-t border-border pt-3"
        >
          <Field id="destination" label="Where">
            <Select id="destination" name="integration_account_id" defaultValue={(choices.find((c) => !c.reason) ?? choices[0])?.value ?? ""}>
              {choices.map((c) => (
                <option key={c.value || "by-hand"} value={c.value}>
                  {c.label}
                </option>
              ))}
            </Select>
          </Field>
          {choices
            .filter((c) => c.mode === "assisted" && c.reason)
            .map((c) => (
              <p key={c.value} className="text-[0.75rem] text-fg-muted">
                {c.name}: {c.reason}
              </p>
            ))}
          <Field
            id="scheduled_local"
            label={`When (${zoneName(timeZone)})`}
            hint={`${
              calendarAt ? `Leave empty for the calendar's time: ${inZone(calendarAt, timeZone)}.` : "Leave empty for the calendar's time."
            } The checks and your AI permissions are applied again at that time.`}
          >
            {/* Safari draws a grey sample date in an empty field, so the calendar's time is
                named beside it, and filled in while it is still ahead (t5-12). */}
            <Input
              id="scheduled_local"
              name="scheduled_local"
              type="datetime-local"
              defaultValue={calendarInput(calendarAt, timeZone, new Date())}
            />
          </Field>
        </ActionForm>
      ) : null}
    </Card>
  );
}

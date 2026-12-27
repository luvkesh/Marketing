import { randomUUID } from "node:crypto";

import { Badge, Card, Disclosure, Field, InlineAlert, Input, PageHeader, type Tone } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ConfirmAction } from "@/components/confirm-action";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { rightsIn } from "@/lib/roles";
import { checkArt } from "@/lib/art";
import { inZone } from "@/lib/publishing";
import {
  CHANGE_STATUS,
  FIELD_LABEL,
  IN_FLIGHT,
  type SiteChange,
  changeActions,
  changeKindLabel,
  changeReviewers,
  changeStatusText,
  checkLabel,
  checksSummary,
  diffFields,
  findingField,
  ownReviewText,
  previewDocument,
} from "@/lib/sites";

import { changeStep, decideChange } from "../../../actions";
import { BeforeAfter } from "./numbers";

/**
 * One site change (backlog 6.1.5): the page as it was against the change, a preview in a
 * sandboxed frame, its checks, the decision, and publishing with the verified link and
 * Roll back.
 */
export default async function ChangePage({
  params,
}: {
  params: Promise<{ org: string; brand: string; site: string; change: string }>;
}) {
  const { org, brand, site: siteId, change: changeId } = await params;
  const back = `/o/${org}/b/${brand}/website/${siteId}`;
  const client = await api(`${back}/changes/${changeId}`);
  const path = { org_id: org, brand_id: brand, site_id: siteId };
  const [brandRow, me, site, change, all, numbers] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path: { org_id: org, brand_id: brand } } }).then(data),
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes/{change_id}", {
        params: { path: { ...path, change_id: changeId } },
      })
      .then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes", { params: { path } }).then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/sites/{site_id}/changes/{change_id}/numbers", {
        params: { path: { ...path, change_id: changeId } },
      })
      .then(data),
  ]);
  const can = changeActions(change, rightsIn(me, org), me.id);
  const zone = brandRow.timezone;
  const status = CHANGE_STATUS[change.status];
  const diff = diffFields(change.before?.fields, change.fields);
  const takenDown = change.kind === "rollback" && Object.keys(change.fields).length === 0;
  const rollbacks = all.filter((c) => c.rollback_of_id === change.id);
  // Each button gets its key when the page is shown, so pressing it again asks once.
  const step = (name: "submit" | "publish" | "rollback") => changeStep.bind(null, org, brand, siteId, change.id, name, randomUUID());
  const ownReview = change.status === "in_review" && change.created_by === me.id;
  // Who else may decide it, to say whom it waits for (or that nobody can yet).
  const members = ownReview
    ? await client
        .GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: org } } })
        .then((r) => r.data ?? null)
        .catch(() => null)
    : null;
  const waitsFor = members ? ownReviewText(changeReviewers(members, brand, me.id)) : null;
  return (
    <>
      {IN_FLIGHT.has(change.status) ? <PollRefresh seconds={5} /> : null}
      <PageHeader title={`${changeKindLabel(change)} of ${change.path}`} description={site.name} />
      <p className="mb-4 text-[0.8125rem]">
        <Link className="text-accent hover:underline" href={back}>
          Back to {site.name}
        </Link>
      </p>
      <Card className="mb-4 flex flex-col gap-2" data-testid="change-status">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={status.tone}>{status.label}</Badge>
          {change.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          <span className="text-[0.8125rem] text-fg-muted">Drafted {inZone(change.created_at, zone)}</span>
        </div>
        <p className="text-[0.8125rem]">{changeStatusText(change)}</p>
        <Timeline change={change} zone={zone} />
        {change.url && change.status === "published" ? (
          <a className="text-[0.8125rem] font-medium text-accent hover:underline" href={change.url} target="_blank" rel="noreferrer">
            Open the published page
          </a>
        ) : null}
        {change.rollback_of_id ? (
          <Link className="text-[0.8125rem] text-accent hover:underline" href={`${back}/changes/${change.rollback_of_id}`}>
            The change it rolls back
          </Link>
        ) : null}
        {rollbacks.map((r) => (
          <Link key={r.id} className="text-[0.8125rem] text-accent hover:underline" href={`${back}/changes/${r.id}`}>
            {`Its rollback: ${CHANGE_STATUS[r.status].label}`}
          </Link>
        ))}
      </Card>

      {can.submit || can.decide || can.redraft || can.publish || can.rollBack || ownReview ? (
        <Card className="mb-4 flex flex-col gap-3" data-testid="change-actions">
          {can.submit ? <ActionForm action={step("submit")} submitLabel="Send for review" /> : null}
          {can.redraft ? (
            <p className="text-[0.8125rem]">
              <Link
                className="font-medium text-accent hover:underline"
                href={`${back}/draft?from=${encodeURIComponent(change.id)}`}
              >
                Edit and check again
              </Link>{" "}
              <span className="text-fg-muted">It opens this draft so you can fix what the checks found.</span>
            </p>
          ) : null}
          {can.decide ? (
            <div className="flex flex-wrap items-end gap-3">
              {can.approve ? (
                <ActionForm
                  action={decideChange.bind(null, org, brand, siteId, change.id, "approved")}
                  submitLabel="Approve"
                />
              ) : null}
              <ActionForm
                action={decideChange.bind(null, org, brand, siteId, change.id, "rejected")}
                submitLabel="Reject"
                variant="secondary"
                className="flex flex-wrap items-end gap-2"
              >
                <Field id="note" label="Why (to reject)">
                  <Input id="note" name="note" maxLength={1000} />
                </Field>
              </ActionForm>
            </div>
          ) : ownReview && !can.redraft ? (
            <p className="text-[0.8125rem] text-fg-muted">
              {waitsFor ? waitsFor.text : "You wrote it, so someone else on your team approves or rejects it."}
              {waitsFor?.invite ? (
                <>
                  {" "}
                  <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/team`}>
                    Open Team
                  </Link>
                </>
              ) : null}
            </p>
          ) : null}
          {can.publish ? (
            <ActionForm action={step("publish")} submitLabel="Publish">
              <p className="text-[0.8125rem] text-fg-muted">
                It goes out as you: a pause or one of your rules can stop it, or hold it for an approval.
              </p>
            </ActionForm>
          ) : null}
          {can.rollBack ? (
            <div className="flex flex-col gap-2">
              <p className="text-[0.8125rem] text-fg-muted">
                {change.kind === "new"
                  ? "Takes the page off the site; your website editor keeps it as a draft."
                  : "Puts the page back as it was before this change."}{" "}
                Refused if the page was edited since it was published.
              </p>
              <ConfirmAction
                action={step("rollback")}
                label="Roll back"
                question={
                  change.kind === "new"
                    ? "This takes the page off your live site now. Go ahead?"
                    : "This puts the live page back as it was before this change, now. Go ahead?"
                }
                confirmLabel="Yes, roll it back"
                pendingLabel="Rolling back…"
              />
            </div>
          ) : null}
        </Card>
      ) : null}

      {change.verified_at ? <BeforeAfter found={numbers} /> : null}

      <Card className="mb-4 flex flex-col gap-3" data-testid="diff">
        <h2 className="font-medium">{change.kind === "new" ? "The new page" : "As it was, and as changed"}</h2>
        {takenDown ? (
          <p className="text-[0.8125rem]">Takes the page off the site; your website editor keeps it as a draft.</p>
        ) : diff.length === 0 ? (
          <p className="text-[0.8125rem] text-fg-muted">No field differs from the page as it was.</p>
        ) : (
          <dl className="flex flex-col gap-3 text-[0.8125rem]">
            {diff.map((d) => (
              <div key={d.field} className="flex flex-col gap-1" data-testid="diff-field">
                <dt className="font-medium">{FIELD_LABEL[d.field]}</dt>
                {change.before ? (
                  <dd className="whitespace-pre-wrap break-words border-l-2 border-danger/40 pl-2 text-fg-muted">
                    <span className="sr-only">As it was: </span>
                    {d.before || "(empty)"}
                  </dd>
                ) : null}
                <dd className="whitespace-pre-wrap break-words border-l-2 border-success/40 pl-2">
                  <span className="sr-only">{change.before ? "Changed to: " : ""}</span>
                  {d.after || "(empty)"}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </Card>

      {takenDown ? null : (
        <Card className="mb-4 flex flex-col gap-2">
          <h2 className="font-medium">Preview</h2>
          <p className="text-[0.8125rem] text-fg-muted">
            The page&apos;s text as it would read, without the site&apos;s theme. Shown in a sandbox: nothing in it runs,
            and images from other sites are not loaded.
          </p>
          <iframe
            title="Preview of the page"
            sandbox=""
            srcDoc={previewDocument(change.fields)}
            className="mos-preview"
          />
        </Card>
      )}

      {change.qa ? <Checks qa={change.qa} zone={zone} /> : null}
    </>
  );
}

function Timeline({ change, zone }: { change: SiteChange; zone: string }) {
  const rows: string[] = [];
  if (change.submitted_at) rows.push(`Sent for review ${inZone(change.submitted_at, zone)}`);
  if (change.decided_at) {
    const what = change.status === "rejected" ? "Rejected" : "Approved";
    rows.push(`${what} ${inZone(change.decided_at, zone)}${change.decision_note ? `: ${change.decision_note}` : ""}`);
  }
  if (change.requested_at) rows.push(`Publishing asked ${inZone(change.requested_at, zone)}`);
  if (change.attempts) rows.push(`${change.attempts} attempt${change.attempts === 1 ? "" : "s"} at your website editor`);
  if (change.verified_at) rows.push(`Verified ${inZone(change.verified_at, zone)}`);
  if (!rows.length) return null;
  return (
    <ul className="flex flex-col gap-1 text-[0.8125rem] text-fg-muted">
      {rows.map((r) => (
        <li key={r}>{r}</li>
      ))}
    </ul>
  );
}

const OUTCOME: Record<string, { label: string; tone: Tone }> = {
  passed: { label: "Passed", tone: "success" },
  warned: { label: "Warning", tone: "warning" },
  failed: { label: "Failed", tone: "danger" },
};
const outcome = (o: string) => OUTCOME[o] ?? { label: o, tone: "danger" as const };

/** The checks: the overall result first, each check behind a disclosure (open when one failed or warned). */
function Checks({ qa, zone }: { qa: NonNullable<SiteChange["qa"]>; zone: string }) {
  const overall = checksSummary(qa);
  return (
    <Card className="flex flex-col gap-2" data-testid="checks">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-medium">Checks</h2>
        <Badge tone={overall.tone}>{overall.label}</Badge>
      </div>
      <p className="text-[0.75rem] text-fg-muted">
        {qa.stage === "pre_publish" ? "Run again before publishing" : "Run when sent for review"}, {inZone(qa.at, zone)}
      </p>
      {qa.outcome === "failed" ? (
        <InlineAlert tone="danger" title="A check failed, so it cannot be approved or published. Edit it and check again." />
      ) : null}
      <Disclosure label="Show each check" openLabel="Hide each check" defaultOpen={overall.open}>
      <ul className="flex flex-col gap-2 text-[0.8125rem]">
        {qa.checks.map((c) => (
          <li key={c.check} className="flex flex-col gap-1" data-testid="check">
            <div className="flex items-center justify-between gap-2">
              <span className="flex min-w-0 items-center gap-2.5">
                <Art name={checkArt({ check: c.check })} size={28} className="shrink-0" />
                <span>{checkLabel(c.check)}</span>
              </span>
              <Badge tone={outcome(c.outcome).tone}>{outcome(c.outcome).label}</Badge>
            </div>
            {c.findings.length ? (
              <ul className="ml-[37px] flex flex-col gap-1 border-l-2 border-border pl-3">
                {c.findings.map((f, i) => (
                  <li key={i}>
                    <span className="font-medium">{findingField(f.field)}</span>: {f.rule}
                    {f.excerpt ? <q className="block text-fg-muted">{f.excerpt}</q> : null}
                  </li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ul>
      </Disclosure>
    </Card>
  );
}

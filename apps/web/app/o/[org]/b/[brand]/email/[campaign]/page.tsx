import { randomUUID } from "node:crypto";

import { dayLabel } from "@/lib/periods";
import { Badge, Card, Disclosure, Field, InlineAlert, Input, PageHeader, Select } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { ConfirmAction } from "@/components/confirm-action";
import { PollRefresh } from "@/components/poll-refresh";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { dateTime, zoneLabel } from "@/lib/when";
import {
  campaignBadge,
  campaignDone,
  cancellable,
  countsLine,
  domainLine,
  halfCount,
  EMAIL_KPI_LABEL,
  IN_FLIGHT,
  recipientStatus,
  SUBJECT_LABEL,
  TEST_OPEN,
  TEST_STATUS,
  testable,
  waitingForTime,
  type CampaignNumbers,
  type SubjectHalf,
  type TestSend,
} from "@/lib/email";
import { FRESHNESS_LABEL, FRESHNESS_TONE, freshnessOf } from "@/lib/freshness";
import { formatMetric } from "@/lib/metrics";
import { inZone } from "@/lib/publishing";

import { cancelCampaign, sendCampaign, sendTest } from "../actions";
import { count } from "@/lib/numbers";
import { can, rightsIn } from "@/lib/roles";

export const dynamic = "force-dynamic";

/** The rates, each with its classification, the counts it used and where they came from. */
function Numbers({ found, when, accounts }: { found: CampaignNumbers; when: (iso: string) => string; accounts: string }) {
  const run = found.runs[found.runs.length - 1];
  // Freshness says how recent the provider's report on this campaign is: none before it reports.
  const reported = found.as_of !== null || found.values.some((v) => v.status === "ok");
  const freshness = found.source && reported ? freshnessOf(found.source.freshness) : null;
  return (
    <Card role="region" aria-labelledby="campaign-numbers" className="mb-4 flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="campaign-numbers" className="font-medium">
          {found.as_of ? `Numbers as of ${dayLabel(found.as_of)}` : "Numbers"}
        </h2>
        {freshness ? <Badge tone={FRESHNESS_TONE[freshness]}>{FRESHNESS_LABEL[freshness]}</Badge> : null}
        {found.source?.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
      </div>
      <dl className="grid max-w-xl grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
        {found.values.map((v) => (
          <div key={v.kpi} className="contents" data-testid={`campaign-${v.kpi}`}>
            <dt className="text-fg-muted">{EMAIL_KPI_LABEL[v.kpi] ?? v.kpi}</dt>
            <dd className="text-right tabular-nums">
              {v.status === "ok" && v.value !== null ? (
                <>
                  {formatMetric(v.value, v.unit, v.currency ?? null)}{" "}
                  <span className="text-fg-muted">
                    ({v.classification}
                    {v.provisional ? ", may still change" : ""})
                  </span>
                </>
              ) : (
                <span className="text-fg-muted">unavailable</span>
              )}
            </dd>
            {v.status !== "ok" && v.reason ? (
              <dd className="col-span-2 text-[0.75rem] text-fg-muted">{v.reason}</dd>
            ) : null}
          </div>
        ))}
        <div className="contents" data-testid="campaign-unsubscribed">
          <dt className="text-fg-muted">Unsubscribed through this email</dt>
          <dd className="text-right tabular-nums">
            {count(found.unsubscribed ?? 0)} <span className="text-fg-muted">(measured)</span>
          </dd>
          <dd className="col-span-2 text-[0.75rem] text-fg-muted">Counted from the email&apos;s own unsubscribe link, as it is used.</dd>
        </div>
      </dl>
      {!reported ? (
        <p className="text-[0.75rem] text-fg-muted" data-testid="campaign-numbers-wait">
          The provider&apos;s report arrives when the account syncs, at least every 6 hours. To see it sooner, open{" "}
          <Link className="text-accent hover:underline" href={accounts}>
            Connected accounts
          </Link>
          , then Sync numbers.
        </p>
      ) : null}
      <Disclosure label="How these are worked out" openLabel="Hide how these are worked out">
        <p className="text-[0.75rem] text-fg-muted">
          Shares of the emails the provider accepted (marked as spam: of those delivered). Marked as spam shows one more
          decimal because mailbox providers act on rates as small as 0.1%. Opens and clicks are not
          measured: the emails carry no hidden tracking image or tracked links.
          {run ? ` From the provider's report read ${when(run.started_at)}, stored unchanged.` : ""}
        </p>
      </Disclosure>
    </Card>
  );
}

/** How each subject line's half did: counts of what happened, not rates, and no winner. */
function Subjects({ halves }: { halves: SubjectHalf[] }) {
  const rows: { key: keyof SubjectHalf; label: string }[] = [
    { key: "recipients", label: "People" },
    { key: "sent", label: "Sent" },
    { key: "delivered", label: "Delivered" },
    { key: "bounced", label: "Bounced" },
    { key: "complained", label: "Marked as spam" },
    { key: "unsubscribed", label: "Unsubscribed" },
  ];
  return (
    <Card role="region" aria-labelledby="subject-test" className="mb-4 flex flex-col gap-3">
      <h2 id="subject-test" className="font-medium">
        Two subject lines
      </h2>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" data-testid="subject-halves">
          <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
            <tr>
              <th className="px-3 py-2 font-medium">
                <span className="sr-only">Count</span>
              </th>
              {halves.map((h) => (
                <th key={h.variant} className="px-3 py-2 font-medium">
                  {SUBJECT_LABEL[h.variant]}
                  <span className="block font-normal text-fg">{h.subject}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((r) => (
              <tr key={r.key}>
                <th scope="row" className="px-3 py-2 text-left font-normal text-fg-muted">
                  {r.label}
                </th>
                {halves.map((h) => (
                  <td key={h.variant} className="px-3 py-2 tabular-nums">
                    {halfCount(h[r.key])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {halves.some((h) => h.recipients === 0) ? (
        <p className="text-[0.75rem]" data-testid="subject-one-half">
          Too few people to split: only one subject line went out, so the two cannot be compared.
        </p>
      ) : null}
      <p className="text-[0.75rem] text-fg-muted">
        Half the people, picked at random, got each subject. Opens are not measured (the emails carry no hidden tracking
        image), so no winner is picked for you. Fewer marked as spam and fewer unsubscribes are good signs. Deliveries and
        bounces arrive as the provider reports them.
      </p>
    </Card>
  );
}

/** Tests sent so far, newest first. */
function Tests({ tests, timeZone }: { tests: TestSend[]; timeZone: string }) {
  if (!tests.length) return null;
  return (
    <ul className="flex flex-col gap-1 text-[0.8125rem]" data-testid="test-sends">
      {tests.map((t) => {
        const s = TEST_STATUS[t.status];
        return (
          <li key={t.id} className="flex flex-wrap items-center gap-2">
            <Badge tone={s.tone}>{s.label}</Badge>
            <span className="text-fg-muted">
              {SUBJECT_LABEL[t.variant]}, asked {inZone(t.created_at, timeZone)}
              {t.reason ? `: ${t.reason}` : ""}
            </span>
          </li>
        );
      })}
    </ul>
  );
}


/** One campaign: what it sends, from where, to whom, and what happened to each message. */
export default async function CampaignPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; campaign: string }>;
  searchParams: Promise<{ done?: string | string[] }>;
}) {
  const { org, brand, campaign } = await params;
  const doneParam = (await searchParams).done;
  const zone = await brandTimeZone(org, brand);
  // One format on the page: "23 Dec 2026, 10:00 IST", in the brand's zone.
  const when = (iso: string | null | undefined) => (iso ? dateTime(iso, zone) : "");
  const base = `/o/${org}/b/${brand}`;
  const here = `${base}/email/${campaign}`;
  const client = await api(here);
  const path = { org_id: org, brand_id: brand, campaign_id: campaign };
  const timeZone = zone;
  const [me, row, numbers, tests, halves] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}", { params: { path } }).then((r) => data(r, here)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/metrics", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/test-sends", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/subjects", { params: { path } }).then(data),
  ]);
  const rights = rightsIn(me, org);
  const people = can(rights, "contacts.read");
  const sender = can(rights, "actions.execute");
  const [preflight, recipients] = people
    ? await Promise.all([
        row.status === "draft"
          ? client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/preflight", { params: { path } }).then(data)
          : Promise.resolve(null),
        row.recipient_count
          ? client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/email-campaigns/{campaign_id}/messages", { params: { path } }).then(data)
          : Promise.resolve([]),
      ])
    : [null, []];
  const status = campaignBadge(row);
  const flying = IN_FLIGHT.has(row.status);
  const testing = tests.some((x) => TEST_OPEN.has(x.status));
  const scheduled = waitingForTime(row);
  const domain = preflight ? domainLine(preflight.domain) : null;
  const done = campaignDone(doneParam, row.recipient_count, row);
  const draft = row.status === "draft";
  const subjectA = halves.find((h) => h.variant === "a")?.subject ?? null;
  // A tag nobody has: the audience is empty for a reason the writer can fix (t5-23).
  const unusedTags =
    people && draft && preflight && preflight.audience === 0 && row.audience_tags.length
      ? (
          await Promise.all(
            row.audience_tags.map((tag) =>
              client
                .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/contacts/count", { params: { path: { org_id: org, brand_id: brand }, query: { tag } } })
                .then((r) => (r.data && r.data.count === 0 ? tag : null)),
            ),
          )
        ).filter((t): t is string => t !== null)
      : [];
  return (
    <>
      {(flying && !scheduled) || testing ? <PollRefresh seconds={5} /> : null}
      <PageHeader title={row.name} description={`From ${row.from_name} <${row.from_address}>`} />
      <Link className="mb-4 inline-block text-sm text-accent hover:underline" href={`${base}/email`}>
        All campaigns
      </Link>
      <Card className="mb-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid="campaign-status">
            <Badge tone={status.tone}>{status.label}</Badge>
          </span>
          {row.data_realm === "demo" ? <Badge tone="warning" wrap>Demo data: simulated provider, sample contacts</Badge> : null}
        </div>
        {done ? <InlineAlert tone={doneParam === "approval" ? "warning" : doneParam === "finished" ? "info" : "success"} title={done} /> : null}
        {row.reason ? <InlineAlert tone={row.status === "failed" ? "danger" : "warning"} title={row.reason} /> : null}
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[9rem_1fr]">
          <dt className="text-fg-muted">Email</dt>
          <dd>
            <Link className="text-accent hover:underline" href={`${base}/studio/adaptations/${row.adaptation_id}`}>
              The approved email
            </Link>
          </dd>
          {row.subject_b ? (
            <>
              <dt className="text-fg-muted">Second subject</dt>
              <dd>{row.subject_b} (half the people get it)</dd>
            </>
          ) : null}
          <dt className="text-fg-muted">Replies go to</dt>
          <dd className="wrap-anywhere">{row.reply_to ?? `${row.from_address} (the sending address; this app does not read replies)`}</dd>
          <dt className="text-fg-muted">Who gets it</dt>
          <dd>{row.audience_tags.length ? `Contacts tagged ${row.audience_tags.join(" or ")}` : "Everyone who agreed to email"}</dd>
          {row.requested_at ? (
            <>
              <dt className="text-fg-muted">Asked to send</dt>
              <dd>{when(row.requested_at)}</dd>
              {row.send_at ? (
                <>
                  <dt className="text-fg-muted">Set to go</dt>
                  <dd data-testid="campaign-send-at">{inZone(row.send_at, timeZone)}</dd>
                </>
              ) : null}
              <dt className="text-fg-muted">Recipients</dt>
              <dd data-testid="campaign-counts">
                {count(row.recipient_count)}: {countsLine(row.counts)}
              </dd>
              <dt className="text-fg-muted">Sent in batches</dt>
              <dd>{row.batches}</dd>
            </>
          ) : null}
          {row.finished_at ? (
            <>
              <dt className="text-fg-muted">Finished</dt>
              <dd>{when(row.finished_at)}</dd>
            </>
          ) : null}
        </dl>
      </Card>

      {row.batches > 0 ? <Numbers found={numbers} when={when} accounts={`${base}/integrations`} /> : null}

      {row.batches > 0 && halves.length ? <Subjects halves={halves} /> : null}

      {sender && testable(row) ? (
        <Card role="region" aria-labelledby="test-send" className="mb-4 flex flex-col gap-3">
          <h2 id="test-send" className="font-medium">
            Send yourself a test
          </h2>
          <ActionForm
            action={sendTest.bind(null, org, brand, campaign, randomUUID())}
            submitLabel="Send test"
            pendingLabel="Sending…"
            variant="secondary"
          >
            <p className="text-[0.8125rem] text-fg-muted">
              One copy goes to {me.email} only, with “[Test]” before the subject, so you can see it as your customers will.
              Up to 5 a day.
            </p>
            {row.subject_b ? (
              <Field id="variant" label="Subject line">
                <Select id="variant" name="variant" defaultValue="a">
                  <option value="a">Subject A (the email&apos;s own){subjectA ? `: ${subjectA}` : ""}</option>
                  <option value="b">Subject B: {row.subject_b}</option>
                </Select>
              </Field>
            ) : null}
          </ActionForm>
          <Tests tests={tests} timeZone={timeZone} />
        </Card>
      ) : null}

      {row.status === "draft" && preflight && domain ? (
        <Card role="region" aria-labelledby="send-campaign" className="mb-4 flex flex-col gap-3">
          <h2 id="send-campaign" className="font-medium">
            Send
          </h2>
          <ul className="flex flex-col gap-1 text-sm">
            <li className="flex flex-wrap items-center gap-2">
              <Badge tone={domain.tone}>{domain.short}</Badge>
              <span className="min-w-0 break-words">{domain.label}</span>
            </li>
            <li data-testid="campaign-audience">
              {count(preflight.audience)} {preflight.audience === 1 ? "contact agrees" : "contacts agree"} to
              email now.
            </li>
            {unusedTags.length ? (
              <li data-testid="campaign-unused-tags">
                No contact has the tag {unusedTags.join(" or ")}. Check the spelling on the{" "}
                <Link className="text-accent hover:underline" href={`${base}/contacts`}>
                  Contacts
                </Link>{" "}
                page.
              </li>
            ) : null}
            {row.subject_b && preflight.audience < 2 ? (
              <li data-testid="campaign-split-too-small">
                Two subject lines need at least 2 people: with {count(preflight.audience)}, the second subject reaches nobody.
              </li>
            ) : null}
          </ul>
          {sender ? (
            <ActionForm
              action={sendCampaign.bind(null, org, brand, campaign, randomUUID(), timeZone)}
              submitLabel="Send campaign"
              pendingLabel="Asking…"
            >
              <Field
                id="send_local"
                label="Send at (optional)"
                hint={`In ${zoneLabel(timeZone)}. Leave empty to send now. A set time is 10 minutes to 60 days ahead.`}
              >
                <Input id="send_local" name="send_local" type="datetime-local" />
              </Field>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" name="confirm" required />
                Yes, email {count(preflight.audience)} {preflight.audience === 1 ? "person" : "people"}. A sent email cannot be called
                back.
              </label>
              <p className="text-[0.8125rem] text-fg-muted">
                The recipients are chosen now and your rules are checked once; a rule can ask for an approval first.
                Anyone who unsubscribes or joins the do-not-email list before their batch goes is skipped. If an approval
                or a pause holds it more than a day past its time, it is not sent late.
              </p>
            </ActionForm>
          ) : null}
        </Card>
      ) : null}

      {cancellable(row.status) && sender ? (
        <Card className="mb-4 flex flex-col gap-2">
          <ConfirmAction
            action={cancelCampaign.bind(null, org, brand, campaign, draft)}
            label={draft ? "Cancel this draft" : "Cancel campaign"}
            question={
              draft
                ? "Cancel the draft? Nothing has gone, and it can no longer be sent."
                : scheduled
                  ? "Cancel the campaign? Nothing has gone yet: it stops before its time and can no longer be sent."
                  : "Cancel the campaign? Recipients not reached yet are skipped. What went cannot be called back."
            }
            confirmLabel={draft ? "Yes, cancel the draft" : "Yes, cancel it"}
            pendingLabel="Cancelling…"
          />
        </Card>
      ) : null}

      {people && recipients.length ? (
        <Card role="region" aria-labelledby="recipients" className="flex flex-col gap-3">
          <h2 id="recipients" className="font-medium">
            Recipients
          </h2>
          <p className="text-sm">{countsLine(row.counts)}</p>
          <Disclosure label="Show each recipient" openLabel="Hide each recipient">
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="recipients">
              <thead className="border-b border-border text-left text-[0.8125rem] text-fg-muted">
                <tr>
                  <th className="px-3 py-2 font-medium">Contact</th>
                  {row.subject_b ? <th className="px-3 py-2 font-medium">Subject</th> : null}
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium">Batch</th>
                  <th className="px-3 py-2 font-medium">Sent at, or why not</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {recipients.map((m) => {
                  const s = recipientStatus(m);
                  return (
                    <tr key={m.id}>
                      <td className="px-3 py-2">
                        <Link className="text-accent hover:underline" href={`${base}/contacts/${m.contact_id}`}>
                          {m.name && m.email ? `${m.name} (${m.email})` : (m.email ?? m.name ?? "Contact")}
                        </Link>
                      </td>
                      {row.subject_b ? <td className="px-3 py-2">{m.variant ? m.variant.toUpperCase() : ""}</td> : null}
                      <td className="px-3 py-2">
                        <Badge tone={s.tone}>{s.label}</Badge>
                      </td>
                      <td className="px-3 py-2">{m.batch ?? ""}</td>
                      <td className="px-3 py-2 text-[0.8125rem] text-fg-muted">
                        {m.skip_reason ??
                          m.error ??
                          (m.status === "unknown" ? "The provider's answer was lost; it is never sent again." : when(m.sent_at))}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          </Disclosure>
        </Card>
      ) : null}
    </>
  );
}

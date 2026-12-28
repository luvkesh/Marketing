import Link from "next/link";
import type { CSSProperties } from "react";
import { Badge, Card, EmptyState, Field, InlineAlert, Input, PageHeader } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ConfirmAction } from "@/components/confirm-action";
import { CopyField } from "@/components/copy-field";
import { MoreFields } from "@/components/more-fields";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { GIVEAWAY_STATUS_LABEL, PICK_STATUS_LABEL, prizeWorth, timeLeft, windowDone } from "@/lib/giveaways";
import { count } from "@/lib/numbers";
import { can, rightsIn } from "@/lib/roles";
import { dateOnly, dateTime } from "@/lib/when";

import { cancelGiveaway, decidePick, drawGiveaway } from "../actions";

/** One giveaway: its rules to post, the draw, and each winner to confirm or set aside. */
export default async function GiveawayPage({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string; giveaway: string }>;
  searchParams: Promise<{ opened?: string }>;
}) {
  const { org, brand, giveaway: id } = await params;
  const opened = (await searchParams).opened === "1";
  const base = `/o/${org}/b/${brand}/giveaways`;
  const client = await api(`${base}/${id}`);
  const path = { org_id: org, brand_id: brand, giveaway_id: id };
  const [rights, g, zone] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((me) => rightsIn(me, org)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/giveaways/{giveaway_id}", { params: { path } }).then((r) => data(r, base)),
    brandTimeZone(org, brand),
  ]);
  const canMake = can(rights, "planning.write");
  const now = new Date();
  const left = timeLeft(g.closes_at, now);
  const readAfterClose = g.comments_read_at !== null && Date.parse(g.comments_read_at) >= Date.parse(g.closes_at);
  const confirmed = g.picks.filter((p) => p.status === "confirmed").length;
  return (
    <>
      <p className="mb-2 text-sm">
        <Link className="text-accent hover:underline" href={base}>
          All giveaways
        </Link>
      </p>
      <PageHeader title={g.title} description={`${GIVEAWAY_STATUS_LABEL[g.status]}. ${g.prize}.`} />
      <div className="mb-4 flex flex-col gap-3 empty:hidden">
        {opened ? (
          <InlineAlert tone="success" title="The giveaway is open">
            Put the rules below in the post&apos;s caption or first comment, so everyone entering can read them.
          </InlineAlert>
        ) : null}
        {g.data_realm === "demo" ? (
          <InlineAlert tone="warning" title="Practice business">
            This giveaway belongs to a practice business: its comments come from the practice platform, not real people.
          </InlineAlert>
        ) : null}
        {g.status === "cancelled" ? (
          <InlineAlert tone="warning" title="Called off">
            {g.cancel_reason ?? "No reason was given."}
          </InlineAlert>
        ) : null}
      </div>

      <div role="region" aria-label="The giveaway at a glance" className="mb-4 grid grid-cols-2 gap-3 sm:flex sm:flex-wrap" data-testid="giveaway-glance">
        <div className="mos-glass-stat">
          <span className="glass-stat-label block">{g.status === "open" ? "Entries close" : "Entries closed"}</span>
          <span className="glass-stat-value block">{g.status === "open" && left ? left : dateOnly(g.closes_at, zone)}</span>
        </div>
        <div className="mos-glass-stat">
          <span className="glass-stat-label block">Entries</span>
          <span className="glass-stat-value block">{g.status === "drawn" ? count(g.entries) : "At the draw"}</span>
        </div>
        <div className="mos-glass-stat">
          <span className="glass-stat-label block">Winners</span>
          <span className="glass-stat-value block">
            {count(confirmed)} of {count(g.winners)}
          </span>
        </div>
        {g.prize_value_minor ? (
          <div className="mos-glass-stat">
            <span className="glass-stat-label block">Prize worth</span>
            <span className="glass-stat-value block">{prizeWorth(g.prize_value_minor, g.currency)}</span>
          </div>
        ) : null}
      </div>

      <Card role="region" aria-labelledby="draw" className="mb-4 flex flex-col gap-3">
        <div className="flex items-center gap-3">
          <Art name={g.status === "drawn" ? "party-popper" : "gift"} size={40} />
          <h2 id="draw" className="font-medium">
            The draw
          </h2>
        </div>
        {g.status === "open" ? (
          left ? (
            <>
              <p className="text-sm">
                Entries are open until {dateTime(g.closes_at, zone)}. Each person counts once, by their first comment that follows the rules. The draw
                opens when entries close.
              </p>
              <div
                className="mos-meter"
                style={{ "--at": windowDone(g.opens_at, g.closes_at, now) } as CSSProperties}
                role="img"
                aria-label={`${Math.round(windowDone(g.opens_at, g.closes_at, now) * 100)}% of the entry time has passed`}
              />
            </>
          ) : (
            <>
              <p className="text-sm">
                Entries closed {dateTime(g.closes_at, zone)}.{" "}
                {readAfterClose
                  ? "The post's comments were read after that, so every entry is in."
                  : "Read the post's comments once more first (Connected accounts, Sync), so late comments made before the close are counted."}
              </p>
              {canMake ? (
                <ConfirmAction
                  action={drawGiveaway.bind(null, org, brand, g.id)}
                  label="Draw the winners"
                  question="The entry list is frozen, the secret is shown on the public record and the winners are picked. This happens once and cannot be redone."
                  confirmLabel="Yes, draw now"
                  pendingLabel="Drawing…"
                />
              ) : null}
            </>
          )
        ) : g.status === "cancelled" ? (
          <p className="text-sm">There is no draw: the giveaway was called off.</p>
        ) : g.picks.length === 0 ? (
          <EmptyState title="No entries">Nobody&apos;s comment followed the rules, so there is no winner.</EmptyState>
        ) : (
          <ol className="flex flex-col divide-y divide-border" data-testid="giveaway-picks">
            {g.picks.map((p) => (
              <li key={p.id} className="flex flex-col gap-2 py-3" data-testid="giveaway-pick">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[0.8125rem] text-fg-muted">Draw {p.round}</span>
                  <span className="font-medium wrap-anywhere">{p.name}</span>
                  <span className="text-[0.8125rem] text-fg-muted">entry {p.position}</span>
                  <Badge tone={p.status === "confirmed" ? "success" : p.status === "set_aside" ? "neutral" : "warning"}>{PICK_STATUS_LABEL[p.status]}</Badge>
                </div>
                {p.status === "set_aside" && p.set_aside_reason ? <p className="text-sm text-fg-muted">{p.set_aside_reason}</p> : null}
                {p.status === "picked" && canMake ? (
                  <>
                    <p className="text-sm">
                      Reply to their comment and ask them to message you within {g.claim_days} days. Check they meet the rules, then confirm them.
                    </p>
                    <div className="flex flex-wrap items-start gap-3">
                      <ActionForm action={decidePick.bind(null, org, brand, g.id, p.id, true)} submitLabel="Confirm as winner" pendingLabel="Confirming…" />
                      <MoreFields label="Set aside and draw again">
                        <ActionForm
                          action={decidePick.bind(null, org, brand, g.id, p.id, false)}
                          submitLabel="Set aside"
                          pendingLabel="Drawing the next…"
                          className="flex flex-col gap-2"
                        >
                          <Field id={`reason-${p.id}`} label="Why" hint="Shown on the public record.">
                            <Input id={`reason-${p.id}`} name="reason" required maxLength={300} placeholder={`Did not reply within ${g.claim_days} days`} />
                          </Field>
                        </ActionForm>
                      </MoreFields>
                    </div>
                  </>
                ) : null}
              </li>
            ))}
          </ol>
        )}
      </Card>

      <Card role="region" aria-labelledby="record" className="mb-4 flex flex-col gap-3">
        <h2 id="record" className="font-medium">
          Public record
        </h2>
        <p className="text-sm">
          Anyone with this address sees the rules and, after the draw, the entry list with shortened names, the secret and the winners. It checks the draw
          again on its own, so nobody has to take your word for it.
        </p>
        <CopyField label="Record address" value={g.record_url} />
        <CopyField
          label="The draw's fingerprint"
          value={g.seed_hash}
          hint="Published now. The secret behind it is shown after the draw, so anyone can see it was fixed before entries closed."
        />
      </Card>

      <Card role="region" aria-labelledby="rules" className="mb-4 flex flex-col gap-3">
        <h2 id="rules" className="font-medium">
          Rules to post
        </h2>
        <p className="text-sm text-fg-muted">Fixed when the giveaway opened. Put them in the caption or the first comment.</p>
        <CopyField label="Rules" value={g.rules_text} multiline />
        {g.post_url ? (
          <a className="text-sm text-accent hover:underline" href={g.post_url} target="_blank" rel="noopener noreferrer">
            Open the post
          </a>
        ) : null}
      </Card>

      {g.status === "open" && canMake ? (
        <Card role="region" aria-label="Call it off" className="flex flex-col gap-3">
          <MoreFields label="Call off the giveaway">
            <ActionForm action={cancelGiveaway.bind(null, org, brand, g.id)} submitLabel="Call it off" pendingLabel="Calling it off…" className="flex flex-col gap-2">
              <Field id="reason" label="Why" hint="Shown on the public record.">
                <Input id="reason" name="reason" required maxLength={500} />
              </Field>
            </ActionForm>
          </MoreFields>
        </Card>
      ) : null}
    </>
  );
}

import { BadgeCheck, Gift, MessageCircle, ScrollText, Shuffle, Trophy, Users } from "lucide-react";
import Link from "next/link";
import type { CSSProperties } from "react";
import { Badge, Card, CurrencyPicker, EmptyState, Field, Input, PageHeader, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { MoreFields } from "@/components/more-fields";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { GIVEAWAY_STATUS_LABEL, prizeWorth, timeLeft, windowDone } from "@/lib/giveaways";
import { count } from "@/lib/numbers";
import { localInput } from "@/lib/publishing";
import { can, rightsIn } from "@/lib/roles";
import { dateOnly } from "@/lib/when";

import { openGiveaway } from "./actions";

const CHANNEL = { instagram: "Instagram", facebook: "Facebook" } as Record<string, string>;

/** Lucky Draw: giveaways on a post, entry rules checked in code, and a draw anyone can check. */
export default async function Giveaways({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/giveaways`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const [rights, giveaways, posts, zone] = await Promise.all([
    client
      .GET("/api/v1/me")
      .then((r) => data(r, base))
      .then((me) => rightsIn(me, org)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/giveaways", { params: { path } }).then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/giveaway-posts", { params: { path } }).then((r) => data(r, base)),
    brandTimeZone(org, brand),
  ]);
  const canMake = can(rights, "planning.write");
  const now = new Date();
  const open = giveaways.filter((g) => g.status === "open");
  const drawn = giveaways.filter((g) => g.status === "drawn");
  const winners = drawn.reduce((n, g) => n + g.picks.filter((p) => p.status === "confirmed").length, 0);
  const entered = drawn.reduce((n, g) => n + g.entries, 0);
  const inAWeek = new Date(now.getTime() + 7 * 86_400_000).toISOString();
  const opener = (
    <>
          <ul className="mos-quiet-rows">
            {(
              [
                [MessageCircle, "Enter by commenting", "People comment on the post to enter."],
                [BadgeCheck, "Free to enter", "No purchase needed, so it stays a giveaway and not a lottery under Indian law."],
                [ScrollText, "Rules written for you", "With what Instagram and Facebook ask every promotion to say."],
              ] as const
            ).map(([Icon, head, body]) => (
              <li key={head} className="mos-quiet-row">
                <Icon className="size-6 text-accent" aria-hidden="true" />
                <span className="min-w-0">
                  <span className="mos-quiet-row-head block">{head}</span>
                  <span className="text-[0.8125rem] text-fg-muted">{body}</span>
                </span>
              </li>
            ))}
          </ul>
          {posts.length === 0 ? (
            <p className="mos-quiet">No published posts yet. A giveaway runs on an Instagram or Facebook post your team has published from here.</p>
          ) : (
            <ActionForm action={openGiveaway.bind(null, org, brand)} submitLabel="Open the giveaway" pendingLabel="Opening…" className="flex flex-col gap-3">
              <Field id="publication_id" label="Post">
                <Select id="publication_id" name="publication_id" required defaultValue={posts[0]?.id}>
                  {posts.map((p) => (
                    <option key={p.id} value={p.id}>
                      {CHANNEL[p.channel] ?? p.channel}
                      {p.published_at ? `, ${dateOnly(p.published_at, zone)}` : ""}: {p.caption || "a post with no words"}
                    </option>
                  ))}
                </Select>
              </Field>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id="title" label="Name">
                  <Input id="title" name="title" required maxLength={120} placeholder="Goa getaway giveaway" />
                </Field>
                <Field id="prize" label="Prize">
                  <Input id="prize" name="prize" required maxLength={300} placeholder="Two nights in Goa for two" />
                </Field>
                <Field id="prize_value" label="What it is worth" hint="Market value. Over ₹10,000, tax is taken before the prize is given.">
                  <Input id="prize_value" name="prize_value" inputMode="decimal" placeholder="25000" />
                </Field>
                <Field id="currency" label="Currency">
                  <CurrencyPicker id="currency" name="currency" defaultValue="INR" />
                </Field>
                <Field id="opens_at" label="Entries open">
                  <Input id="opens_at" name="opens_at" type="datetime-local" required defaultValue={localInput(now.toISOString(), zone)} />
                </Field>
                <Field id="closes_at" label="Entries close">
                  <Input id="closes_at" name="closes_at" type="datetime-local" required defaultValue={localInput(inAWeek, zone)} />
                </Field>
                <Field id="keyword" label="Word the comment must have (optional)" hint="For example #goa. Leave empty to count any comment.">
                  <Input id="keyword" name="keyword" maxLength={40} placeholder="#goa" />
                </Field>
                <Field id="winners" label="Winners">
                  <Input id="winners" name="winners" type="number" min={1} max={10} defaultValue={1} />
                </Field>
              </div>
              <MoreFields label="More rules: tags, who may enter, claiming, tax">
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field id="min_mentions" label="Friends to tag (Instagram only)" hint="Facebook does not allow asking for tags.">
                    <Select id="min_mentions" name="min_mentions" defaultValue="0">
                      <option value="0">None</option>
                      <option value="1">1</option>
                      <option value="2">2</option>
                      <option value="3">3</option>
                    </Select>
                  </Field>
                  <Field id="excluded" label="Accounts that may not win" hint="Staff or partners, separated by commas.">
                    <Input id="excluded" name="excluded" placeholder="@ourstaff, @partner" />
                  </Field>
                  <Field id="min_age" label="Youngest age to enter">
                    <Input id="min_age" name="min_age" type="number" min={13} max={25} defaultValue={18} />
                  </Field>
                  <Field id="residency" label="Who may enter">
                    <Input id="residency" name="residency" maxLength={100} defaultValue="India" />
                  </Field>
                  <Field id="claim_days" label="Days a winner has to reply">
                    <Input id="claim_days" name="claim_days" type="number" min={1} max={30} defaultValue={7} />
                  </Field>
                  <Field id="tax_paid_by" label="Tax on the prize is paid by">
                    <Select id="tax_paid_by" name="tax_paid_by" defaultValue="brand">
                      <option value="brand">Us</option>
                      <option value="winner">The winner</option>
                    </Select>
                  </Field>
                </div>
              </MoreFields>
            </ActionForm>
          )}
    </>
  );
  return (
    <>
      <PageHeader
        title="Lucky Draw"
        description="Run a giveaway on one of your posts: people enter by commenting, the rules are checked for you, and the winner is picked in a way anyone can check."
      />

      <div role="region" aria-label="Your giveaways in numbers" className="mos-figures mb-4">
        {(
          [
            ["Open now", open.length, Gift],
            ["Drawn", drawn.length, Shuffle],
            ["People who entered", entered, Users],
            ["Winners confirmed", winners, Trophy],
          ] as const
        ).map(([label, value, Icon]) => (
          <div key={label} className="mos-figure">
            <span className="mos-figure-label">
              <Icon className="mos-figure-icon" aria-hidden="true" />
              {label}
            </span>
            <span className="mos-figure-value">{count(value)}</span>
          </div>
        ))}
      </div>

      <Card role="region" aria-labelledby="your-giveaways" className="mb-4 flex flex-col gap-3">
        <h2 id="your-giveaways" className="font-medium">
          Your giveaways
        </h2>
        {giveaways.length === 0 ? (
          canMake ? (
            <p className="mos-quiet">None yet. Open one below on a post you have published.</p>
          ) : (
            <EmptyState title="No giveaways yet">Giveaways your team opens appear here.</EmptyState>
          )
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2" data-testid="giveaways">
            {giveaways.map((g) => {
              const left = g.status === "open" ? timeLeft(g.closes_at, now) : null;
              const winner = g.picks.find((p) => p.status === "confirmed") ?? g.picks.find((p) => p.status === "picked");
              return (
                <li key={g.id} data-testid="giveaway">
                  <Link href={`${base}/${g.id}`} className="tile flex h-full gap-3 p-4">
                    {g.picture_version_id ? (
                      // eslint-disable-next-line @next/next/no-img-element -- a signed file route, as the media library shows it
                      <img
                        src={`/o/${org}/b/${brand}/assets/versions/${g.picture_version_id}/file`}
                        alt="The giveaway's post"
                        width={112}
                        height={112}
                        loading="lazy"
                        className="aspect-square w-28 shrink-0 self-start rounded-xl object-cover"
                      />
                    ) : (
                      <span className="mos-cover w-24 shrink-0 self-start">
                        <span className="mos-cover-art">
                          <Art name={g.status === "drawn" ? "party-popper" : "gift"} size={40} />
                        </span>
                      </span>
                    )}
                    <span className="flex min-w-0 flex-col gap-1">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="font-medium wrap-anywhere">{g.title}</span>
                        <Badge tone={g.status === "open" ? "success" : "neutral"}>{GIVEAWAY_STATUS_LABEL[g.status]}</Badge>
                        {g.data_realm === "demo" ? <Badge tone="warning">practice</Badge> : null}
                      </span>
                      <span className="text-sm wrap-anywhere">
                        {g.prize}
                        {g.prize_value_minor ? ` · worth ${prizeWorth(g.prize_value_minor, g.currency)}` : ""}
                      </span>
                      <span className="text-[0.8125rem] text-fg-muted">
                        {CHANNEL[g.channel] ?? g.channel} ·{" "}
                        {g.status === "open"
                          ? (left ?? "Closed, ready to draw")
                          : g.status === "drawn"
                            ? `${count(g.entries)} entries${winner ? ` · ${winner.name}` : ""}`
                            : "Called off"}
                      </span>
                      {g.status === "open" ? (
                        <span
                          className="mos-meter mt-1"
                          style={{ "--at": windowDone(g.opens_at, g.closes_at, now) } as CSSProperties}
                          role="img"
                          aria-label={`Entries close ${dateOnly(g.closes_at, zone)}`}
                        />
                      ) : null}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      {canMake ? (
        <Card role="region" aria-labelledby="new-giveaway" className="flex flex-col gap-3">
          <h2 id="new-giveaway" className="font-medium">
            Open a giveaway
          </h2>
          {giveaways.length ? <MoreFields label="Open another giveaway">{opener}</MoreFields> : opener}
        </Card>
      ) : null}
    </>
  );
}

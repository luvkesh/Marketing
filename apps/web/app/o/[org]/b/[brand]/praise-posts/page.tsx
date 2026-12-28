import { Badge, EmptyState, Field, Input, PageHeader, Select, Textarea, buttonVariants } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { CopyField } from "@/components/copy-field";
import { MoreFields } from "@/components/more-fields";
import { PraiseCard } from "@/components/praise-card";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { LOOKS, MAX_WORDS, NAME_STYLES, PERMISSION_HOW, monthOf, praiseNumbers, startingWords } from "@/lib/praise";
import { can, rightsIn } from "@/lib/roles";

import { allowQuote, changeQuote, makePicture, withdrawQuote } from "./actions";

/**
 * Praise Posts (backlog RM.2): 4 and 5 star reviews, once their writers said yes, as post
 * pictures and on a wall of love for the business's website. The page leads with the
 * customers' own words; the yes is recorded by a person and says how it was given.
 */
export default async function PraisePosts({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/praise-posts`);
  const path = { org_id: org, brand_id: brand };
  const [zone, me, praise] = await Promise.all([
    brandTimeZone(org, brand),
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/praise", { params: { path } }).then(data),
  ]);
  const writer = can(rightsIn(me, org), "creative.write");
  const allowed = praise.quotes.filter((q) => q.status === "allowed");
  const withdrawn = praise.quotes.filter((q) => q.status === "withdrawn");
  const numbers = praiseNumbers(praise.quotes, praise.candidates, praise.on_wall);
  const [lead, ...rest] = allowed;

  return (
    <>
      <PageHeader
        title="Praise Posts"
        description="Your happiest customers' words, as ready post pictures and a wall of love for your website. Only with each customer's yes."
      />

      <section className="mb-4 grid gap-3 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]" aria-label="Your praise" data-testid="praise-top">
        {lead ? (
          <PraiseCard
            big
            words={lead.excerpt}
            name={lead.shown_name}
            rating={lead.rating}
            where={lead.channel_name}
            when={monthOf(lead.reviewed_at, zone)}
            look={lead.style}
            testId="praise-lead"
          />
        ) : (
          <PraiseCard
            big
            look="paper"
            words="Your customers' kindest words will show here, once they say you may share them."
            name={null}
            rating={5}
            where={null}
            testId="praise-lead"
          />
        )}
        <div className="grid grid-cols-2 gap-3" data-testid="praise-numbers">
          <article className="mos-card-hero col-span-2 flex flex-col gap-2">
            <span className="mos-figure-label">On your wall of love</span>
            <span className="mos-figure-value">{numbers.onWall}</span>
            <span className="mos-figure-foot">Real reviews only. Practice ones stay in the app.</span>
          </article>
          <article className="mos-figure">
            <span className="mos-figure-label">Pictures ready</span>
            <span className="mos-figure-value">{numbers.pictures}</span>
          </article>
          <article className="mos-figure">
            <span className="mos-figure-label">Good reviews to ask</span>
            <span className="mos-figure-value">{numbers.toAsk}</span>
          </article>
        </div>
      </section>

      <section className="mos-panel mb-4" data-testid="praise-ready">
        <div className="mos-panel-head">
          <h2 className="mos-panel-title">Ready to post</h2>
          {allSample(allowed) ? <span className="mos-live" data-tone="warning">Sample reviews</span> : null}
        </div>
        {allowed.length === 0 ? (
          <EmptyState title="No praise yet">
            Ask a happy customer below. Once they say yes, their words become a picture here.
          </EmptyState>
        ) : (
          <div className="mos-praise-wall">
            {[...(lead ? [lead] : []), ...rest].map((q) => (
              <div key={q.id} className="flex flex-col gap-2" data-testid="praise-quote">
                {q.picture_status === "ready" && q.picture_url ? (
                  // A short-lived link to object storage: Next's image optimiser cannot fetch it.
                  // eslint-disable-next-line @next/next/no-img-element
                  <img className="mos-praise-picture" src={q.picture_url} alt={`“${q.excerpt}”${q.shown_name ? `, ${q.shown_name}` : ""}`} />
                ) : (
                  <PraiseCard words={q.excerpt} name={q.shown_name} rating={q.rating} where={q.channel_name} when={monthOf(q.reviewed_at, zone)} look={q.style} />
                )}
                <div className="flex flex-wrap items-center gap-2 text-[0.8125rem]">
                  {q.data_realm === "demo" && !allSample(allowed) ? <Badge tone="warning">Demo data</Badge> : null}
                  <Badge tone={q.on_wall ? "success" : "neutral"}>{q.on_wall ? "On the wall" : "Not on the wall"}</Badge>
                  {q.picture_status === "checking" ? <Badge tone="info">Picture being checked</Badge> : null}
                  {q.picture_status === "ready" && q.picture_asset_id ? (
                    <Link className="text-accent" href={`${base}/assets/${q.picture_asset_id}`}>
                      Open in media library
                    </Link>
                  ) : null}
                </div>
                {writer ? (
                  <div className="flex flex-wrap gap-2">
                    {q.picture_drawable ? (
                      <ActionForm
                        action={makePicture.bind(null, org, brand, q.id)}
                        submitLabel={q.picture_status === "none" ? "Make the picture" : "Make it again"}
                        variant={q.picture_status === "none" ? "primary" : "secondary"}
                        size="sm"
                        confirmOnSave={false}
                      />
                    ) : (
                      <p className="text-[0.8125rem] text-fg-muted">The picture draws English and Hindi letters and emoji, not these letters; this quote shows on your wall.</p>
                    )}
                    <ActionForm
                      action={changeQuote.bind(null, org, brand, q.id)}
                      submitLabel={q.on_wall ? "Take off the wall" : "Put on the wall"}
                      variant="secondary"
                      size="sm"
                      confirmOnSave={false}
                    >
                      <input type="hidden" name="wall" value={q.on_wall ? "off" : "on"} />
                    </ActionForm>
                  </div>
                ) : null}
                {writer ? (
                  <MoreFields label="Look and permission">
                    <ActionForm action={changeQuote.bind(null, org, brand, q.id)} submitLabel="Change the look" variant="secondary" size="sm" confirmOnSave={false}>
                      <Field id={`look-${q.id}`} label="Look">
                        <Select id={`look-${q.id}`} name="style" defaultValue={q.style}>
                          {LOOKS.map((l) => (
                            <option key={l.value} value={l.value}>
                              {l.label}
                            </option>
                          ))}
                        </Select>
                      </Field>
                    </ActionForm>
                    <p className="text-[0.8125rem] text-fg-muted">
                      Their yes: {PERMISSION_HOW.find((p) => p.value === q.permission_how)?.label.toLowerCase()}. “{q.permission_note}”
                    </p>
                    <ActionForm action={withdrawQuote.bind(null, org, brand, q.id)} submitLabel="They changed their mind" variant="danger-quiet" size="sm" confirmOnSave={false} />
                  </MoreFields>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="mos-panel mb-4" data-testid="praise-wall-link">
        <div className="mos-panel-head">
          <h2 className="mos-panel-title">Your wall of love</h2>
        </div>
        <p className="text-[0.8125rem] text-fg-muted">
          A page of the quotes you put on the wall. Share the link, or paste the code into your website where the wall should show.
        </p>
        <div className="flex flex-wrap gap-2">
          <a className={buttonVariants({ variant: "secondary", size: "sm" })} href={praise.wall_url} target="_blank" rel="noopener">
            Open the wall
          </a>
        </div>
        <MoreFields label="Link and code for your website">
          <CopyField label="Link to the wall" value={praise.wall_url} />
          <CopyField label="Code for your website" value={praise.embed_html} multiline />
        </MoreFields>
      </section>

      <section className="mos-panel mb-4" data-testid="praise-to-ask">
        <div className="mos-panel-head">
          <h2 className="mos-panel-title">Good reviews to ask about</h2>
          {allSample(praise.candidates) ? <span className="mos-live" data-tone="warning">Sample reviews</span> : null}
        </div>
        {praise.candidates.length === 0 ? (
          <EmptyState title="No good reviews waiting">
            4 and 5 star reviews show here as they come in. <Link className="text-accent" href={`${base}/review-magnet`}>Review Magnet</Link> asks every customer for one.
          </EmptyState>
        ) : (
          <>
            <p className="text-[0.8125rem] text-fg-muted">
              A review belongs to the person who wrote it. Ask first: reply under their review with the words below, then record their yes here.
            </p>
            <div className="mos-praise-wall">
              {praise.candidates.map((c) => (
                <div key={c.review_id} className="flex flex-col gap-2" data-testid="praise-candidate">
                  <PraiseCard look="paper" words={c.text} name={c.author_name} rating={c.rating} where={c.channel_name} when={monthOf(c.reviewed_at, zone)}>
                    {c.data_realm === "demo" && !allSample(praise.candidates) ? (
                      <span>
                        <Badge tone="warning">Demo data</Badge>
                      </span>
                    ) : null}
                  </PraiseCard>
                  <MoreFields label="Ask for their yes">
                    <CopyField label="Reply with this under the review" value={c.ask_words} multiline />
                    <Link className="text-[0.8125rem] text-accent" href={`${base}/reviews`}>
                      Go to Reviews to reply
                    </Link>
                  </MoreFields>
                  {writer ? (
                    <MoreFields label="They said yes">
                      <ActionForm action={allowQuote.bind(null, org, brand, c.review_id)} submitLabel="Save with their yes" resetOnSuccess>
                        <Field id={`words-${c.review_id}`} label="Their words" hint={`Shorten them if you like, up to ${MAX_WORDS} letters, but don't change them.`}>
                          <Textarea id={`words-${c.review_id}`} name="excerpt" defaultValue={startingWords(c.text)} maxLength={MAX_WORDS} rows={4} required />
                        </Field>
                        <Field id={`name-${c.review_id}`} label="Show their name as">
                          <Select id={`name-${c.review_id}`} name="name_style" defaultValue="first_initial">
                            {NAME_STYLES.map((n) => (
                              <option key={n.value} value={n.value}>
                                {n.label}
                              </option>
                            ))}
                          </Select>
                        </Field>
                        <Field id={`how-${c.review_id}`} label="How they said yes">
                          <Select id={`how-${c.review_id}`} name="permission_how" defaultValue="review_reply">
                            {PERMISSION_HOW.map((p) => (
                              <option key={p.value} value={p.value}>
                                {p.label}
                              </option>
                            ))}
                          </Select>
                        </Field>
                        <Field id={`note-${c.review_id}`} label="What they said, and when" hint="Kept as the record of their yes.">
                          <Input id={`note-${c.review_id}`} name="permission_note" placeholder="Replied “Yes, first name only” on 28 Dec" required minLength={3} maxLength={500} />
                        </Field>
                        <Field id={`look-new-${c.review_id}`} label="Picture look">
                          <Select id={`look-new-${c.review_id}`} name="style" defaultValue="night">
                            {LOOKS.map((l) => (
                              <option key={l.value} value={l.value}>
                                {l.label}
                              </option>
                            ))}
                          </Select>
                        </Field>
                        <label className="flex items-center gap-2 text-[0.875rem]">
                          <input type="checkbox" name="on_wall" defaultChecked /> Show on my wall of love
                        </label>
                      </ActionForm>
                    </MoreFields>
                  ) : null}
                </div>
              ))}
            </div>
          </>
        )}
      </section>

      <section className="mos-panel mb-4 text-[0.8125rem]">
        <div className="mos-panel-head">
          <h2 className="mos-panel-title">Sharing reviews the way Google asks</h2>
        </div>
        <ul className="flex list-disc flex-col gap-1 pl-5 text-fg-muted">
          <li>A review belongs to the person who wrote it. Use it only once they say yes, and name them only as they agreed.</li>
          <li>Their words stay their own: you may shorten them, never reword them.</li>
          <li>Pictures say “on Google”, with no stars beside Google’s name.</li>
          <li>If someone changes their mind, their quote leaves your wall at once.</li>
        </ul>
      </section>

      {withdrawn.length > 0 ? (
        <section className="mos-panel mb-4 text-[0.8125rem]" data-testid="praise-withdrawn">
          <div className="mos-panel-head">
            <h2 className="mos-panel-title">Permission taken back</h2>
          </div>
          <ul className="flex flex-col gap-1 text-fg-muted">
            {withdrawn.map((q) => (
              <li key={q.id}>
                “{q.excerpt}”{q.withdrawn_at ? `, taken back ${monthOf(q.withdrawn_at, zone)}` : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </>
  );
}

/** Every item is sample data: one label on the panel instead of a chip on each card. */
function allSample(items: readonly { data_realm: string }[]): boolean {
  return items.length > 0 && items.every((i) => i.data_realm === "demo");
}

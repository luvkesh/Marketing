import { Badge, Field, InlineAlert, Input, SitePicture } from "@mos/ui";
import { Check } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { PollRefresh } from "@/components/poll-refresh";
import {
  type BrandScan,
  type SiteRead,
  LOGO_KIND,
  SOCIAL_LABEL,
  changeLines,
  copyRefusal,
  pageLabel,
  pictureSrc,
  pictureState,
  priceShown,
  readFailure,
  readProgress,
  scanState,
  wasKept,
} from "@/lib/website-scan";
import { dateTime } from "@/lib/when";

import { draftVoice, keepFromScan, readWebsite } from "../app/o/[org]/b/[brand]/setup/actions";

function Pick({ name, value, kept, children }: { name: string; value: string; kept: boolean; children: React.ReactNode }) {
  return (
    <label className="mos-chip">
      {/* Kept already: shown ticked, and settled. */}
      <input type="checkbox" name={name} value={value} defaultChecked disabled={kept} />
      <span aria-hidden="true" className="mos-chip-box" />
      <span className="flex flex-wrap items-center gap-2">{children}</span>
      {kept ? <Badge tone="success">Kept</Badge> : null}
    </label>
  );
}

/** The form to read a website, for a business that has none read yet or wants another. */
function ReadForm({ org, brand, back, domain }: { org: string; brand: string; back: string; domain?: string }) {
  return (
    <ActionForm action={readWebsite.bind(null, org, brand, back)} submitLabel="Read my website" pendingLabel="Starting…">
      <Field id="scan_website" label="Your website" hint="We read its public pages only, and follow its robots.txt file.">
        <Input id="scan_website" name="website" placeholder="example.com" defaultValue={domain ?? ""} maxLength={300} required />
      </Field>
      <label className="mos-chip -mt-1 self-start">
        <input type="checkbox" name="confirm_website" />
        <span aria-hidden="true" className="mos-chip-box" />
        This is our own website, and the AI may read it
      </label>
    </ActionForm>
  );
}

/** Refresh: reads the same website again; what changed shows once it is scanned. */
export function RefreshWebsite({ org, brand, back, domain }: { org: string; brand: string; back: string; domain: string }) {
  return (
    <ActionForm
      action={readWebsite.bind(null, org, brand, back)}
      submitLabel="Refresh"
      pendingLabel="Starting…"
      variant="secondary"
      className="flex items-center gap-2"
    >
      <input type="hidden" name="website" value={domain} />
      <input type="hidden" name="confirm_website" value="on" />
    </ActionForm>
  );
}

/**
 * The website step: read the site, then show what the scan found with a tick box for each
 * colour, font, logo and product, what changed since the last scan, and Refresh.
 */
export function WebsiteScanReview({
  org,
  brand,
  back,
  read,
  scan,
  timeZone,
  website,
}: {
  org: string;
  brand: string;
  back: string;
  read: SiteRead | null;
  scan: BrandScan | null;
  /** The business's saved website: offered to read when it is not the address read last. */
  website?: string | null;
  /** The brand's time zone, for when the site was last read. */
  timeZone: string;
}) {
  const brandBase = `/o/${org}/b/${brand}`;
  const state = scanState(read, scan);
  if (state === "none") return <ReadForm org={org} brand={brand} back={back} domain={website ?? undefined} />;
  if (state === "reading") {
    return (
      <div className="flex flex-col gap-3" role="status">
        <PollRefresh seconds={5} />
        <p className="text-sm font-medium">Reading {read?.domain}…</p>
        <p className="text-sm text-fg-muted">
          {read ? readProgress(read) : "Looking for your pages"}. This page updates by itself. You can carry on with the next
          steps and come back.
        </p>
      </div>
    );
  }
  if (state === "failed") {
    return (
      <div className="flex flex-col gap-4">
        <InlineAlert tone="warning" title="We couldn't read your website">
          {readFailure(read?.reason ?? null)} You can carry on without it: add your colours, fonts and logo on{" "}
          <Link className="text-accent hover:underline" href={`${brandBase}/guidelines`}>
            Brand guidelines
          </Link>{" "}
          whenever you like, or try another address below.
        </InlineAlert>
        <ReadForm org={org} brand={brand} back={back} domain={website ?? read?.domain} />
      </div>
    );
  }
  if (state === "unreadable" || !scan) {
    return (
      <div className="flex flex-col gap-4">
        <InlineAlert tone="warning" title="We read your website but found nothing we could use">
          Its pages may need JavaScript to show their content, which we don&apos;t run. You can carry on without it and add your
          colours, fonts and logo on{" "}
          <Link className="text-accent hover:underline" href={`${brandBase}/guidelines`}>
            Brand guidelines
          </Link>{" "}
          yourself.
        </InlineAlert>
        <ReadForm org={org} brand={brand} back={back} domain={website ?? scan?.domain ?? read?.domain} />
      </div>
    );
  }

  const found = scan.found;
  const changes = changeLines(scan.changes);
  const domain = scan.domain;
  const nothing =
    !found.colors.length && !found.fonts.length && !found.logos.length && !found.products.length && !found.images.length;
  const pictureBadge = (url: string) => {
    const state = pictureState(scan, url);
    if (state === "copied") return <Badge tone="success">In Media library</Badge>;
    if (state === "requested") return <Badge>Copying…</Badge>;
    if (state === "refused") return <Badge tone="warning">Couldn&apos;t copy</Badge>;
    return null;
  };
  const refusalNote = (url: string) => {
    const refusal = copyRefusal(scan, url);
    return refusal ? <span className="text-[12px] text-fg-muted">{refusal.why}</span> : null;
  };
  const copying = [...found.logos, ...found.images].some((p) => pictureState(scan, p.url) === "requested");
  return (
    <div className="flex flex-col gap-5">
      {copying ? <PollRefresh seconds={5} /> : null}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-fg-muted">
          Read {scan.pages_scanned} {scan.pages_scanned === 1 ? "page" : "pages"} of <span className="font-medium text-fg">{domain}</span> on{" "}
          {dateTime(scan.created_at, timeZone)}.
        </p>
        <RefreshWebsite org={org} brand={brand} back={back} domain={domain} />
      </div>

      {scan.changes ? (
        <section aria-label="What changed since last time" className="rounded-[20px] border border-border/70 bg-surface-raised p-4 shadow-xs">
          <h3 className="mb-1 text-sm font-semibold">What changed since last time</h3>
          {changes.length ? (
            <ul className="list-disc pl-5 text-sm">
              {changes.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-fg-muted">Nothing changed on your website since the last read.</p>
          )}
        </section>
      ) : null}

      {found.name || found.tagline || found.description ? (
        <section aria-label="How your website describes you" className="flex flex-col gap-1 text-sm">
          {found.name ? <p className="text-base font-semibold">{found.name.text}</p> : null}
          {found.tagline ? <p className="italic">“{found.tagline.text}”</p> : null}
          {found.description ? <p className="text-fg-muted">{found.description.text}</p> : null}
        </section>
      ) : null}

      {nothing ? (
        <p className="text-sm text-fg-muted">We found no colours, fonts, logo or products to keep on these pages.</p>
      ) : (
        <ActionForm action={keepFromScan.bind(null, org, brand, scan.id, back)} submitLabel="Keep what's ticked">
          {found.colors.length ? (
            <fieldset>
              <legend className="mb-1.5 text-[13px] font-medium">Colours</legend>
              <div className="mos-chips">
                {found.colors.map((c) => (
                  <Pick key={c.hex} name="colors" value={c.hex} kept={wasKept(scan, "colors", c.hex)}>
                    <span aria-hidden="true" className="size-6 rounded-full border border-border shadow-xs" style={{ backgroundColor: c.hex }} />
                    <span className="font-mono">{c.hex}</span>
                    {c.role === "theme" ? <Badge>Main colour</Badge> : null}
                    {c.role === "neutral" ? <span className="text-fg-muted">neutral</span> : null}
                  </Pick>
                ))}
              </div>
            </fieldset>
          ) : null}
          {found.fonts.length ? (
            <fieldset>
              <legend className="mb-1.5 text-[13px] font-medium">Fonts</legend>
              <div className="mos-chips">
                {found.fonts.map((f) => (
                  <Pick key={f.family} name="fonts" value={f.family} kept={wasKept(scan, "fonts", f.family)}>
                    {f.family}
                  </Pick>
                ))}
              </div>
            </fieldset>
          ) : null}
          {found.logos.length ? (
            <fieldset>
              <legend className="mb-1.5 text-[13px] font-medium">Logos</legend>
              <div className="mos-chips">
                {found.logos.map((l, i) => (
                  <Pick key={l.url} name="logos" value={l.url} kept={wasKept(scan, "logos", l.url)}>
                    <SitePicture src={pictureSrc(scan, l.url)} alt={`Logo ${i + 1} from your website`} className="h-8 max-w-24 object-contain" />
                    <span className="text-fg-muted">{LOGO_KIND[l.kind]}</span>
                    {pictureBadge(l.url)}
                    {refusalNote(l.url)}
                  </Pick>
                ))}
              </div>
            </fieldset>
          ) : null}
          {found.products.length ? (
            <fieldset>
              <legend className="mb-1.5 text-[13px] font-medium">Products</legend>
              <div className="mos-chips">
                {found.products.map((p) => (
                  <Pick key={p.key} name="products" value={p.key} kept={wasKept(scan, "products", p.key)}>
                    <span className="font-medium">{p.name}</span>
                    <span className="text-fg-muted">{priceShown(p)}</span>
                    <span className="text-[12px] text-fg-muted">from {pageLabel(p.page, domain)}</span>
                  </Pick>
                ))}
              </div>
            </fieldset>
          ) : null}
          {found.images.length ? (
            <fieldset>
              <legend className="mb-1.5 text-[13px] font-medium">Photos</legend>
              <ul className="mos-picture-grid">
                {found.images.map((img, i) => {
                  const refusal = copyRefusal(scan, img.url);
                  // Some refused photos can be ticked again; any other photo already asked for is settled.
                  const asked = pictureState(scan, img.url) !== null;
                  const settled = asked && !refusal?.again;
                  return (
                    <li key={img.url}>
                      <label className="mos-picture h-full p-2">
                        <SitePicture
                          src={pictureSrc(scan, img.url)}
                          alt={img.alt ?? `Photo ${i + 1} from your website`}
                          className="aspect-square w-full rounded-[18px] object-cover"
                          missingClassName="aspect-square w-full rounded-[18px]"
                        />
                        <span className="mos-picture-tick" aria-hidden="true">
                          <Check className="size-3" strokeWidth={3.5} />
                        </span>
                        <input type="checkbox" name="images" value={img.url} disabled={settled} />
                        <span className="flex items-center gap-1.5 text-[13px]">
                          {asked ? pictureBadge(img.url) : `Photo ${i + 1}`}
                        </span>
                        {refusalNote(img.url)}
                      </label>
                    </li>
                  );
                })}
              </ul>
            </fieldset>
          ) : null}
          {found.images.length || found.logos.length ? (
            <label className="mos-chip self-start">
              <input type="checkbox" name="pictures_owned" />
              These pictures are our own, and we may use them in our marketing
            </label>
          ) : null}
          <p className="text-[13px] text-fg-muted">
            Colours, fonts and logos go to{" "}
            <Link className="text-accent hover:underline" href={`${brandBase}/guidelines`}>
              Brand guidelines
            </Link>{" "}
            and replace what is there for each. Products go to{" "}
            <Link className="text-accent hover:underline" href={`${brandBase}/catalog`}>
              Products
            </Link>
            ; one you already have is updated. Logos and photos you tick are copied to your{" "}
            <Link className="text-accent hover:underline" href={`${brandBase}/assets`}>
              Media library
            </Link>
            . If you don&apos;t tick that they&apos;re your own, add their licence there before using them in a post. A picture you tick is
            copied even if the site that serves it asks robots to stay out.
          </p>
        </ActionForm>
      )}

      {found.socials.length ? (
        <section aria-label="Your social pages" className="text-sm">
          <h3 className="mb-1.5 text-[13px] font-medium">Your social pages</h3>
          <ul className="flex flex-wrap gap-3">
            {found.socials.map((s) => (
              <li key={s.url}>
                <a className="text-accent hover:underline" href={s.url} rel="noopener noreferrer" target="_blank">
                  {SOCIAL_LABEL[s.platform] ?? s.platform}
                </a>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section aria-label="Your brand voice" className="rounded-[20px] border border-border/70 bg-surface-raised p-4 shadow-xs">
        <h3 className="mb-1 text-sm font-semibold">Your brand voice</h3>
        <p className="mb-2 text-sm text-fg-muted">
          The AI can read the same pages and draft how you describe yourself: your positioning, values and tone of voice. You
          check each draft on Brand guidelines before it&apos;s used.
        </p>
        <ActionForm
          action={draftVoice.bind(null, org, brand, scan.site_read_id, back)}
          submitLabel="Draft my brand voice"
          pendingLabel="Asking…"
          variant="secondary"
        />
      </section>
    </div>
  );
}

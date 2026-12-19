import { Badge, Card, Disclosure, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { datesText } from "@/lib/festivals";
import {
  BUTTONS,
  DAYS,
  LISTING_ROLES,
  PHOTO_CATEGORIES,
  checkText,
  dayName,
  dayTimes,
  kindLabel,
  listingStatus,
  updateLine,
  weekLines,
} from "@/lib/listing";
import { inZone } from "@/lib/publishing";

import { addPhoto, postOffer, postUpdate, setHours, setSpecialDay } from "./actions";

type Upkeep = components["schemas"]["ListingUpkeepOut"];
type Update = components["schemas"]["ListingUpdateOut"];
type Asset = components["schemas"]["AssetOut"];

/** Google Business Profile upkeep (backlog L.3): what is live, what needs attention, and
 * the forms for an offer, an update, opening hours and a photo. Every change goes out only
 * through the Action Gateway. */
export default async function Listing({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/listing`);
  const path = { org_id: org, brand_id: brand };
  const [brandRow, me, upkeep, updates, assets] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then(data),
    client.GET("/api/v1/me").then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/listing-upkeep", { params: { path } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/listing-updates", { params: { path, query: { limit: 30 } } }).then(data),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", { params: { path, query: { status: "active", limit: 100 } } }).then(data),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const canAct = LISTING_ROLES.includes(role);
  const zone = brandRow.timezone;
  const pictures = assets.filter(
    (a) => (a.kind === "image" || a.kind === "logo") && a.current_version && ["valid", "expiring"].includes(a.licence_state),
  );
  return (
    <>
      <PageHeader
        title="Google listing"
        description="Offers, opening hours and photos on your Google Business Profile, kept fresh."
      />
      <Disclosure label="How this works" openLabel="Hide how this works" className="mb-4">
        <p className="max-w-2xl text-[13px] text-fg-muted">
          Each change goes to Google as you, once your controls allow it, and shows Live only when Google confirms it. This
          page shows what was set from here: a change made in Google&apos;s own app is not read back yet. Answering
          questions on the listing is not possible, because Google closed that door for every app in November 2025.
        </p>
      </Disclosure>
      {upkeep.length === 0 ? (
        <Card>
          <EmptyState title="No Google listing connected yet">
            Connect your Google Business Profile under{" "}
            <Link className="underline" href={`${base}/integrations`}>
              Connected accounts
            </Link>
            . Then post offers, set your hours and add photos from here.
          </EmptyState>
        </Card>
      ) : (
        upkeep.map((u) => (
          <Account key={u.integration_account_id} u={u} org={org} brand={brand} base={base} canAct={canAct} pictures={pictures} />
        ))
      )}
      {updates.length ? (
        <Card className="mt-4">
          <h2 className="mb-2 font-medium">Recent changes</h2>
          <ul className="flex flex-col gap-2 text-[13px]" data-testid="listing-updates">
            {updates.map((r) => (
              <UpdateRow key={r.id} r={r} zone={zone} />
            ))}
          </ul>
        </Card>
      ) : null}
    </>
  );
}

function UpdateRow({ r, zone }: { r: Update; zone: string }) {
  const s = listingStatus(r.status);
  return (
    <li className="flex flex-col gap-1" data-testid="listing-update">
      <span className="flex flex-wrap items-center gap-2">
        <Badge tone={s.tone}>{s.label}</Badge>
        <span className="font-medium">{kindLabel(r.kind)}</span>
        <span className="text-fg-muted">{inZone(r.verified_at ?? r.created_at, zone)}</span>
        {r.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
      </span>
      <span className="whitespace-pre-wrap">{updateLine(r)}</span>
      {r.reason ? <span className="text-fg-muted">{r.reason}</span> : null}
    </li>
  );
}

function Account({
  u,
  org,
  brand,
  base,
  canAct,
  pictures,
}: {
  u: Upkeep;
  org: string;
  brand: string;
  base: string;
  canAct: boolean;
  pictures: Asset[];
}) {
  const id = u.integration_account_id;
  return (
    <section className="mb-4 flex flex-col gap-4" aria-label={u.account_name} data-testid="listing-account">
      <Card data-testid="listing-checks">
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <h2 className="font-medium">Needs attention</h2>
          <span className="text-[13px] text-fg-muted">{u.account_name}</span>
          {u.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        </div>
        {u.checks.length === 0 ? (
          <p className="text-[13px] text-fg-muted">Nothing right now. Your listing is up to date.</p>
        ) : (
          <ul className="flex flex-col gap-2 text-[13px]">
            {u.checks.map((c) => {
              const t = checkText(c);
              return (
                <li key={`${c.key}-${JSON.stringify(c.facts)}`} data-testid="listing-check">
                  <span className="font-medium">{t.title}. </span>
                  <span className="text-fg-muted">{t.body}</span>
                </li>
              );
            })}
          </ul>
        )}
        {u.in_progress ? (
          <p className="mt-2 text-[13px] text-fg-muted">
            {u.in_progress} {u.in_progress === 1 ? "change is" : "changes are"} on the way or did not go through. See Recent
            changes below.
          </p>
        ) : null}
      </Card>
      <Card data-testid="listing-now">
        <h2 className="mb-2 font-medium">Set from here</h2>
        <dl className="grid gap-2 text-[13px] sm:grid-cols-[10rem_1fr]">
          <dt className="text-fg-muted">Offers running</dt>
          <dd>
            {u.running_offers.length
              ? u.running_offers.map((o) => (
                  <div key={o.id}>
                    {String(o.content.title ?? "")} ({o.starts_on && o.ends_on ? datesText(o.starts_on, o.ends_on) : ""})
                  </div>
                ))
              : "None"}
          </dd>
          <dt className="text-fg-muted">Opening hours</dt>
          <dd>{u.hours ? weekLines(u.hours.content).map((l) => <div key={l}>{l}</div>) : "Not set from here yet"}</dd>
          <dt className="text-fg-muted">Special days ahead</dt>
          <dd>{u.special_days.length ? u.special_days.map((d) => <div key={d.id}>{updateLine(d)}</div>) : "None"}</dd>
          <dt className="text-fg-muted">Last photo</dt>
          <dd>{u.last_photo ? updateLine(u.last_photo) : "None yet"}</dd>
        </dl>
      </Card>
      {canAct ? (
        <Card className="flex flex-col gap-2">
          <h2 className="font-medium">Make a change</h2>
          <Disclosure label="Post an offer" openLabel="Hide the offer form">
            <ActionForm action={postOffer.bind(null, org, brand, id)} submitLabel="Post offer" resetOnSuccess className="flex flex-col gap-3 pt-2">
              <Field id={`offer-title-${id}`} label="Offer title">
                <Input id={`offer-title-${id}`} name="title" maxLength={100} required />
              </Field>
              <Field id={`offer-summary-${id}`} label="What is the offer?" hint="An offer is a promise to customers. Check the price and the dates.">
                <Textarea id={`offer-summary-${id}`} name="summary" rows={3} maxLength={1500} required />
              </Field>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id={`offer-starts-${id}`} label="First day">
                  <Input id={`offer-starts-${id}`} name="starts_on" type="date" required />
                </Field>
                <Field id={`offer-ends-${id}`} label="Last day">
                  <Input id={`offer-ends-${id}`} name="ends_on" type="date" required />
                </Field>
              </div>
              <Field id={`offer-code-${id}`} label="Coupon code (optional)">
                <Input id={`offer-code-${id}`} name="coupon_code" maxLength={100} />
              </Field>
              <Field id={`offer-url-${id}`} label="Link to use the offer (optional)">
                <Input id={`offer-url-${id}`} name="redeem_url" type="url" placeholder="https://" />
              </Field>
              <Field id={`offer-terms-${id}`} label="Terms (optional)">
                <Textarea id={`offer-terms-${id}`} name="terms" rows={2} maxLength={5000} />
              </Field>
            </ActionForm>
          </Disclosure>
          <Disclosure label="Post an update" openLabel="Hide the update form">
            <ActionForm action={postUpdate.bind(null, org, brand, id)} submitLabel="Post update" resetOnSuccess className="flex flex-col gap-3 pt-2">
              <Field id={`update-summary-${id}`} label="What is new?">
                <Textarea id={`update-summary-${id}`} name="summary" rows={3} maxLength={1500} required />
              </Field>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id={`update-button-${id}`} label="Button">
                  <Select id={`update-button-${id}`} name="button" defaultValue="">
                    {BUTTONS.map((b) => (
                      <option key={b.value} value={b.value}>
                        {b.label}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id={`update-url-${id}`} label="Button link" hint="Not needed for Call now.">
                  <Input id={`update-url-${id}`} name="button_url" type="url" placeholder="https://" />
                </Field>
              </div>
            </ActionForm>
          </Disclosure>
          <Disclosure label="Set opening hours" openLabel="Hide the hours form">
            <ActionForm action={setHours.bind(null, org, brand, id)} submitLabel="Save hours" className="flex flex-col gap-2 pt-2">
              <p className="text-[13px] text-fg-muted">This replaces the whole week. Leave a day empty if you are closed.</p>
              {DAYS.map((d) => {
                const now = dayTimes(u.hours?.content, d);
                return (
                  <div key={d} className="grid grid-cols-[7rem_1fr_1fr] items-center gap-2 text-[13px]">
                    <span>{dayName(d)}</span>
                    <Input name={`open_${d}`} type="time" aria-label={`${dayName(d)} opens`} defaultValue={now.open} />
                    <Input
                      name={`close_${d}`}
                      type="time"
                      aria-label={`${dayName(d)} closes`}
                      defaultValue={now.close === "24:00" ? "00:00" : now.close}
                    />
                  </div>
                );
              })}
            </ActionForm>
          </Disclosure>
          <Disclosure label="Set hours for a special day" openLabel="Hide the special day form">
            <ActionForm action={setSpecialDay.bind(null, org, brand, id)} submitLabel="Save special day" resetOnSuccess className="flex flex-col gap-3 pt-2">
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id={`special-day-${id}`} label="Day">
                  <Input id={`special-day-${id}`} name="day" type="date" required />
                </Field>
                <Field id={`special-name-${id}`} label="What is it? (optional)">
                  <Input id={`special-name-${id}`} name="name" maxLength={100} placeholder="Diwali" />
                </Field>
              </div>
              <label className="flex items-center gap-2 text-[13px]">
                <input type="checkbox" name="closed" /> Closed that day
              </label>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id={`special-open-${id}`} label="Opens">
                  <Input id={`special-open-${id}`} name="open" type="time" />
                </Field>
                <Field id={`special-close-${id}`} label="Closes">
                  <Input id={`special-close-${id}`} name="close" type="time" />
                </Field>
              </div>
            </ActionForm>
          </Disclosure>
          <Disclosure label="Add a photo" openLabel="Hide the photo form">
            {pictures.length === 0 ? (
              <p className="pt-2 text-[13px] text-fg-muted">
                No picture is ready. Upload one in your{" "}
                <Link className="underline" href={`${base}/assets`}>
                  Media library
                </Link>{" "}
                and say you may use it.
              </p>
            ) : (
              <ActionForm action={addPhoto.bind(null, org, brand, id)} submitLabel="Add photo" resetOnSuccess className="flex flex-col gap-3 pt-2">
                <Field id={`photo-asset-${id}`} label="Picture" hint="From your Media library. JPEG or PNG, at least 250 pixels on the short side.">
                  <Select id={`photo-asset-${id}`} name="asset_version_id" required defaultValue="">
                    <option value="" disabled>
                      Pick a picture
                    </option>
                    {pictures.map((a) => (
                      <option key={a.id} value={a.current_version?.id}>
                        {a.title}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id={`photo-category-${id}`} label="What it shows">
                  <Select id={`photo-category-${id}`} name="category" defaultValue="ADDITIONAL">
                    {PHOTO_CATEGORIES.map((c) => (
                      <option key={c.value} value={c.value}>
                        {c.label}
                      </option>
                    ))}
                  </Select>
                </Field>
              </ActionForm>
            )}
          </Disclosure>
        </Card>
      ) : null}
    </section>
  );
}

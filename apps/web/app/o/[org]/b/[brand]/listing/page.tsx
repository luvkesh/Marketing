import { randomUUID } from "node:crypto";

import {
  Badge,
  Button,
  Card,
  Disclosure,
  EmptyState,
  Field,
  Input,
  PageHeader,
  Select,
  Textarea,
} from "@mos/ui";
import Link from "next/link";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { api, data } from "@/lib/api";
import {
  BUTTONS,
  DAYS,
  PHOTO_CATEGORIES,
  TILES,
  type TileKey,
  checkText,
  dayName,
  dayTimes,
  kindLabel,
  listingStatus,
  tileState,
  updateLine,
} from "@/lib/listing";
import { inZone } from "@/lib/publishing";
import { can, rightsIn } from "@/lib/roles";

import {
  addPhoto,
  postOffer,
  postUpdate,
  setHours,
  setSpecialDay,
} from "./actions";

type Upkeep = components["schemas"]["ListingUpkeepOut"];
type Update = components["schemas"]["ListingUpdateOut"];
type Asset = components["schemas"]["AssetOut"];

/** The library's tile (packages/ui styles.css `.tile`), centred; a link lifts on hover. */
const TILE = "tile group items-center gap-2 text-center focus-visible:outline-2 focus-visible:outline-accent";

/** Google Business Profile upkeep (backlog L.3). One thing to do next, five tiles (offer,
 * update, hours, special day, photo) that each show what is set and open their form, and
 * the history folded away. Every change goes out only through the Action Gateway. */
export default async function Listing({
  params,
  searchParams,
}: {
  params: Promise<{ org: string; brand: string }>;
  searchParams: Promise<{ do?: string }>;
}) {
  const { org, brand } = await params;
  const wanted = (await searchParams).do;
  const open = TILES.find((t) => t.key === wanted)?.key;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/listing`);
  const path = { org_id: org, brand_id: brand };
  const [brandRow, me, upkeep, updates, assets] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } })
      .then(data),
    client.GET("/api/v1/me").then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/listing-upkeep", {
        params: { path },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/listing-updates", {
        params: { path, query: { limit: 30 } },
      })
      .then(data),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/assets", {
        params: { path, query: { status: "active", limit: 100 } },
      })
      .then(data),
  ]);
  const rights = rightsIn(me, org);
  const canAct = can(rights, "actions.execute");
  const zone = brandRow.timezone;
  const pictures = assets.filter(
    (a) =>
      (a.kind === "image" || a.kind === "logo") &&
      a.current_version &&
      ["valid", "expiring"].includes(a.licence_state),
  );
  return (
    <>
      <PageHeader
        title="Google listing"
        description="Keep your Google Business Profile fresh: offers, hours and photos."
      />
      {upkeep.length === 0 ? (
        <Card>
          <EmptyState title="No Google listing connected yet">
            Connect your Google Business Profile under{" "}
            <Link className="text-accent hover:underline" href={`${base}/integrations`}>
              Connected accounts
            </Link>
            . Then post offers, set your hours and add photos from here.
          </EmptyState>
        </Card>
      ) : (
        upkeep.map((u) => (
          <Account
            key={u.integration_account_id}
            u={u}
            org={org}
            brand={brand}
            base={base}
            canAct={canAct}
            pictures={pictures}
            open={open}
          />
        ))
      )}
      <div className="mt-6 flex flex-col gap-2">
        {updates.length ? (
          <Disclosure
            label={`History (${updates.length})`}
            openLabel="Hide history"
          >
            <ul
              className="flex flex-col gap-3 pt-2 text-[0.8125rem]"
              data-testid="listing-updates"
            >
              {updates.map((r) => (
                <UpdateRow key={r.id} r={r} zone={zone} />
              ))}
            </ul>
          </Disclosure>
        ) : null}
        <Disclosure label="How this works" openLabel="Hide how this works">
          <p className="max-w-2xl pt-2 text-[0.8125rem] text-fg-muted">
            Each change goes to Google as you, once your controls allow it, and
            shows Live only when Google confirms it. This page shows what was
            set from here: a change made in Google&apos;s own app is not read
            back yet. Answering questions on the listing is not possible,
            because Google closed that door for every app in November 2025.
          </p>
        </Disclosure>
      </div>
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
        <span className="text-fg-muted">
          {inZone(r.verified_at ?? r.created_at, zone)}
        </span>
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
  open,
}: {
  u: Upkeep;
  org: string;
  brand: string;
  base: string;
  canAct: boolean;
  pictures: Asset[];
  open: TileKey | undefined;
}) {
  const id = u.integration_account_id;
  const [first, ...others] = u.checks.map(checkText);
  const needs = new Set(u.checks.map((c) => checkText(c).form));
  const tile = TILES.find((t) => t.key === open);
  return (
    <section
      className="mb-6 flex flex-col gap-5"
      aria-label={u.account_name}
      data-testid="listing-account"
    >
      <div
        className="flex flex-wrap items-center gap-5 rounded-3xl border border-border bg-gradient-to-br from-surface to-surface-muted p-6 shadow-sm"
        data-testid="listing-checks"
      >
        <Art
          name={
            (first
              ? TILES.find((t) => t.key === first.form)?.art
              : undefined) ?? "badge-check"
          }
          size={72}
          eager
        />
        {/* A basis, so on a phone the words drop below the picture instead of shrinking. */}
        <div className="flex min-w-0 flex-1 basis-60 flex-col gap-1">
          <span className="flex flex-wrap items-center gap-2 text-[0.8125rem] text-fg-muted">
            {u.account_name}
            {u.data_realm === "demo" ? (
              <Badge tone="warning">Demo data</Badge>
            ) : null}
          </span>
          <h2 className="text-xl font-semibold">
            {first ? first.title : "Your listing is up to date"}
          </h2>
          <p className="max-w-xl text-[0.875rem] text-fg-muted">
            {first
              ? first.body
              : "Nothing to do right now. We will tell you when something needs you."}
          </p>
          {others.length ? (
            <p className="text-[0.8125rem] text-fg-muted">
              Also:{" "}
              {others.map((o, i) => (
                <span key={o.title}>
                  {i ? ", " : ""}
                  {canAct ? (
                    <Link
                      className="underline"
                      href={`${base}/listing?do=${o.form}#change`}
                    >
                      {o.title.toLowerCase()}
                    </Link>
                  ) : (
                    o.title.toLowerCase()
                  )}
                </span>
              ))}
            </p>
          ) : null}
          {u.in_progress ? (
            <p className="text-[0.8125rem] text-fg-muted">
              {u.in_progress}{" "}
              {u.in_progress === 1 ? "change is" : "changes are"} on the way.
              See History below.
            </p>
          ) : null}
        </div>
        {first && canAct ? (
          <Button asChild>
            <Link href={`${base}/listing?do=${first.form}#change`}>
              {TILES.find((t) => t.key === first.form)?.action}
            </Link>
          </Button>
        ) : null}
      </div>
      <ul
        className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5"
        data-testid="listing-now"
      >
        {TILES.map((t) => {
          const body = (
            <>
              {needs.has(t.key) ? (
                <span
                  className="absolute right-4 top-4 h-2.5 w-2.5 rounded-full bg-warning"
                  aria-label="Needs attention"
                />
              ) : null}
              <Art name={t.art} size={56} />
              <span className="font-medium">{t.label}</span>
              <span className="line-clamp-2 text-[0.75rem] text-fg-muted">
                {tileState(t.key, u)}
              </span>
              {/* The library tile keeps its own rim, so the open one says so in words. */}
              {canAct && open === t.key ? <span className="tile-status">Open below</span> : null}
            </>
          );
          // Only the roles that change the listing can open a tile's form.
          return (
            <li key={t.key}>
              {canAct ? (
                <Link
                  href={
                    open === t.key
                      ? `${base}/listing`
                      : `${base}/listing?do=${t.key}#change`
                  }
                  scroll={false}
                  aria-current={open === t.key ? "true" : undefined}
                  className={`${TILE} tile-link`}
                  data-testid={`listing-tile-${t.key}`}
                >
                  {body}
                </Link>
              ) : (
                <div className={TILE} data-testid={`listing-tile-${t.key}`}>
                  {body}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {tile && canAct ? (
        <div
          id="change"
          className="mx-auto w-full max-w-2xl scroll-mt-24 rounded-3xl border border-border bg-surface p-6 shadow-sm"
          data-testid="listing-form"
        >
          <h2 className="mb-1 text-lg font-semibold">{tile.action}</h2>
          <p className="mb-3 text-[0.8125rem] text-fg-muted">{tile.hint}</p>
          {tile.key === "offer" ? (
            <>
              <ActionForm
                action={postOffer.bind(null, org, brand, id, randomUUID())}
                submitLabel="Post offer"
                resetOnSuccess
                className="flex flex-col gap-3 pt-2"
              >
                <Field id={`offer-title-${id}`} label="Offer title">
                  <Input
                    id={`offer-title-${id}`}
                    name="title"
                    maxLength={100}
                    required
                  />
                </Field>
                <Field id={`offer-summary-${id}`} label="What is the offer?">
                  <Textarea
                    id={`offer-summary-${id}`}
                    name="summary"
                    rows={3}
                    maxLength={1500}
                    required
                  />
                </Field>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field id={`offer-starts-${id}`} label="First day">
                    <Input
                      id={`offer-starts-${id}`}
                      name="starts_on"
                      type="date"
                      required
                    />
                  </Field>
                  <Field id={`offer-ends-${id}`} label="Last day">
                    <Input
                      id={`offer-ends-${id}`}
                      name="ends_on"
                      type="date"
                      required
                    />
                  </Field>
                </div>
                <Disclosure
                  keepMounted
                  label="Coupon, link and terms"
                  openLabel="Hide coupon, link and terms"
                >
                  <div className="flex flex-col gap-3 pt-2">
                    <Field
                      id={`offer-code-${id}`}
                      label="Coupon code (optional)"
                    >
                      <Input
                        id={`offer-code-${id}`}
                        name="coupon_code"
                        maxLength={100}
                      />
                    </Field>
                    <Field
                      id={`offer-url-${id}`}
                      label="Link to use the offer (optional)"
                    >
                      <Input
                        id={`offer-url-${id}`}
                        name="redeem_url"
                        type="url"
                        placeholder="https://"
                      />
                    </Field>
                    <Field id={`offer-terms-${id}`} label="Terms (optional)">
                      <Textarea
                        id={`offer-terms-${id}`}
                        name="terms"
                        rows={2}
                        maxLength={5000}
                      />
                    </Field>
                  </div>
                </Disclosure>
              </ActionForm>
            </>
          ) : tile.key === "update" ? (
            <>
              <ActionForm
                action={postUpdate.bind(null, org, brand, id, randomUUID())}
                submitLabel="Post update"
                resetOnSuccess
                className="flex flex-col gap-3 pt-2"
              >
                <Field id={`update-summary-${id}`} label="What is new?">
                  <Textarea
                    id={`update-summary-${id}`}
                    name="summary"
                    rows={3}
                    maxLength={1500}
                    required
                  />
                </Field>
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field id={`update-button-${id}`} label="Button">
                    <Select
                      id={`update-button-${id}`}
                      name="button"
                      defaultValue=""
                    >
                      {BUTTONS.map((b) => (
                        <option key={b.value} value={b.value}>
                          {b.label}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field
                    id={`update-url-${id}`}
                    label="Button link"
                    hint="Starts with https://. Not needed for Call now."
                  >
                    <Input
                      id={`update-url-${id}`}
                      name="button_url"
                      type="url"
                      placeholder="https://"
                    />
                  </Field>
                </div>
              </ActionForm>
            </>
          ) : tile.key === "hours" ? (
            <>
              <ActionForm
                action={setHours.bind(null, org, brand, id, randomUUID())}
                submitLabel="Save hours"
                className="flex flex-col gap-2 pt-2"
              >
                {/* Ticking Closed hides that day's times, which are then not used. A day
                    with no hours on a saved week starts ticked, so an empty time field (which
                    Safari draws with a grey placeholder time) never stands for "open". */}
                <div
                  aria-hidden
                  className="grid grid-cols-[minmax(0,6rem)_5rem_minmax(0,1fr)_minmax(0,1fr)] gap-2 text-[0.75rem] text-fg-muted"
                >
                  <span />
                  <span />
                  <span>Opens</span>
                  <span>Closes</span>
                </div>
                {DAYS.map((d) => {
                  const now = dayTimes(u.hours?.content, d);
                  return (
                    <div
                      key={d}
                      className="group/closed grid grid-cols-[minmax(0,6rem)_5rem_minmax(0,1fr)_minmax(0,1fr)] items-center gap-2 text-[0.8125rem]"
                    >
                      <span>{dayName(d)}</span>
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          name={`closed_${d}`}
                          aria-label={`Closed on ${dayName(d)}`}
                          defaultChecked={u.hours != null && !now.open}
                        />
                        Closed
                      </label>
                      <Input
                        name={`open_${d}`}
                        type="time"
                        aria-label={`${dayName(d)} opens`}
                        defaultValue={now.open}
                        className="min-w-0 group-has-checked/closed:hidden"
                      />
                      <Input
                        name={`close_${d}`}
                        type="time"
                        aria-label={`${dayName(d)} closes`}
                        className="min-w-0 group-has-checked/closed:hidden"
                        defaultValue={
                          now.close === "24:00" ? "00:00" : now.close
                        }
                      />
                    </div>
                  );
                })}
              </ActionForm>
            </>
          ) : tile.key === "special" ? (
            <>
              <ActionForm
                action={setSpecialDay.bind(null, org, brand, id, randomUUID())}
                submitLabel="Save special day"
                resetOnSuccess
                className="flex flex-col gap-3 pt-2"
              >
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field id={`special-day-${id}`} label="Day">
                    <Input
                      id={`special-day-${id}`}
                      name="day"
                      type="date"
                    />
                  </Field>
                  <Field
                    id={`special-name-${id}`}
                    label="What is it? (optional)"
                  >
                    <Input
                      id={`special-name-${id}`}
                      name="name"
                      maxLength={100}
                      placeholder="Diwali"
                    />
                  </Field>
                </div>
                {/* Ticking Closed hides the times, which are then not used. */}
                <div className="group/closed flex flex-col gap-3">
                  <label className="flex items-center gap-2 text-[0.8125rem]">
                    <input type="checkbox" name="closed" /> Closed that day
                  </label>
                  <div className="grid gap-3 group-has-checked/closed:hidden sm:grid-cols-2">
                    <Field id={`special-open-${id}`} label="Opens">
                      <Input id={`special-open-${id}`} name="open" type="time" />
                    </Field>
                    <Field id={`special-close-${id}`} label="Closes" hint="Before the opening time means the next day.">
                      <Input
                        id={`special-close-${id}`}
                        name="close"
                        type="time"
                      />
                    </Field>
                  </div>
                </div>
              </ActionForm>
            </>
          ) : (
            <>
              {pictures.length === 0 ? (
                <p className="pt-2 text-[0.8125rem] text-fg-muted">
                  No picture is ready. Upload one in your{" "}
                  <Link className="text-accent hover:underline" href={`${base}/assets`}>
                    Media library
                  </Link>{" "}
                  and say you may use it.
                </p>
              ) : (
                <ActionForm
                  action={addPhoto.bind(null, org, brand, id, randomUUID())}
                  submitLabel="Add photo"
                  resetOnSuccess
                  className="flex flex-col gap-3 pt-2"
                >
                  <Field
                    id={`photo-asset-${id}`}
                    label="Picture"
                    hint="From your Media library. JPEG or PNG, at least 250 pixels on the short side."
                  >
                    <Select
                      id={`photo-asset-${id}`}
                      name="asset_version_id"
                      required
                      defaultValue=""
                    >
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
                    <Select
                      id={`photo-category-${id}`}
                      name="category"
                      defaultValue="ADDITIONAL"
                    >
                      {PHOTO_CATEGORIES.map((c) => (
                        <option key={c.value} value={c.value}>
                          {c.label}
                        </option>
                      ))}
                    </Select>
                  </Field>
                </ActionForm>
              )}
            </>
          )}
        </div>
      ) : null}
    </section>
  );
}

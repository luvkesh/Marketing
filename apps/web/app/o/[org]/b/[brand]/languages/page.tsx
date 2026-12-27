import { CurrencyPicker, Badge, Card, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { Globe2, Languages, MapPin } from "lucide-react";

import { ActionForm } from "@/components/action-form";
import { MoreFields } from "@/components/more-fields";
import { PlacePicker } from "@/components/place-picker";
import { api, data } from "@/lib/api";
import { countryChoices, countryName } from "@/lib/countries";
import { BRAND_LANGUAGES, glossaryText, languageLabel, marketName } from "@/lib/languages";
import { placeLabel } from "@/lib/places";
import { can, rightsIn } from "@/lib/roles";

import { addMarket, saveLanguages, saveMarket } from "./actions";

const STATUS_WORDS = { active: "Selling now", planned: "Planned", paused: "Paused", exited: "Stopped" } as const;
const STATUS_TONE = { active: "success", planned: "info", paused: "warning", exited: "neutral" } as const;

const nameOf = (c: string) => countryName(c, "en-IN");

type Market = {
  id: string;
  country: string;
  region: string;
  places: string[];
  languages: string[];
  currency: string;
  status: keyof typeof STATUS_WORDS;
};

/** A market's fields, for adding one or changing it. */
function MarketFields({ market, languages, main }: { market?: Market; languages: string[]; main?: string }) {
  const country = market?.country ?? "IN";
  // A language the business stopped writing in stays shown, ticked, while the market still
  // has it, so saving the market never drops it without the person seeing it.
  const leftover = (market?.languages ?? []).filter((code) => !languages.includes(code));
  const offered = [...languages, ...leftover];
  return (
    <>
      {/* Three across only when the card is wide enough (its width, not the window's): large text stacks them. */}
      <div className="@container">
        <div className="grid items-start gap-3 @2xl:grid-cols-3">
          <Field id={`country-${market?.id ?? "new"}`} label="Country">
            <Select id={`country-${market?.id ?? "new"}`} name="country" defaultValue={country} disabled={Boolean(market)}>
              {countryChoices(country)
                .map((c) => [c, nameOf(c)] as const)
                .sort((a, b) => a[1].localeCompare(b[1]))
                .map(([c, n]) => (
                  <option key={c} value={c}>
                    {n}
                  </option>
                ))}
            </Select>
          </Field>
          <Field id={`region-${market?.id ?? "new"}`} label="Name (optional)" hint="Such as Tamil Nadu or Dubai.">
            <Input id={`region-${market?.id ?? "new"}`} name="region" maxLength={100} defaultValue={market?.region ?? ""} />
          </Field>
          <Field
            id={`currency-${market?.id ?? "new"}`}
            label="Currency"
            hint={market ? "Prices in its posts are in this." : "Prices in its posts are in this. Leave empty for the country's own, such as AED for Dubai."}
          >
            <CurrencyPicker
              id={`currency-${market?.id ?? "new"}`}
              name="currency"
              defaultValue={market?.currency ?? ""}
              emptyLabel={market ? undefined : "The country's own"}
              describedBy={`currency-${market?.id ?? "new"}-hint`}
            />
          </Field>
        </div>
      </div>
      {market ? <input type="hidden" name="country" value={country} /> : null}
      {country === "IN" ? (
        <PlacePicker
          name="places"
          legend="States or cities (optional)"
          kinds={["region", "city"]}
          // A new market's country can change: outside India the picker holds no states or cities.
          countryField={market ? undefined : "country"}
          defaultValues={market?.places ?? []}
          hint={market ? "Leave empty for all of India." : "For a market in India. Leave empty for the whole country."}
        />
      ) : (
        <input type="hidden" name="places" value={(market?.places ?? []).join(", ")} />
      )}
      <fieldset className="min-w-0">
        <legend className="mb-2 text-[0.8125rem] font-medium text-fg">Languages its posts are written in</legend>
        {offered.length ? (
          <>
            <div className="mos-chips">
              {offered.map((code) => (
                <label key={code} className="mos-chip">
                  <input type="checkbox" name="languages" value={code} defaultChecked={market ? market.languages.includes(code) : code === main} />
                  {languageLabel(code)}
                </label>
              ))}
            </div>
            {leftover.length ? (
              <p className="mt-2 text-[0.8125rem] text-fg-muted">
                {leftover.map(languageLabel).join(", ")} {leftover.length === 1 ? "is" : "are"} no longer one of your languages. Untick{" "}
                {leftover.length === 1 ? "it" : "them"} to stop writing this market&apos;s posts in {leftover.length === 1 ? "it" : "them"}.
              </p>
            ) : null}
          </>
        ) : (
          <p className="text-[0.8125rem] text-fg-muted">Choose your languages above first.</p>
        )}
      </fieldset>
      {market ? (
        <Field id={`status-${market.id}`} label="Status">
          <Select id={`status-${market.id}`} name="status" defaultValue={market.status} className="w-auto">
            {Object.entries(STATUS_WORDS).map(([k, w]) => (
              <option key={k} value={k}>
                {w}
              </option>
            ))}
          </Select>
        </Field>
      ) : null}
    </>
  );
}

export default async function LanguagesPage({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const client = await api(`/o/${org}/b/${brand}/languages`);
  const path = { params: { path: { org_id: org, brand_id: brand } } };
  const [settings, markets, me] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/languages", path).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/markets", path).then((r) => data(r)),
    client.GET("/api/v1/me").then((r) => data(r)),
  ]);
  const rights = rightsIn(me, org);
  const canLanguages = can(rights, "guidelines.write");
  const canMarkets = can(rights, "catalog.write");
  const chosen = settings?.languages ?? ["en-IN"];
  const main = settings?.main_language ?? "en-IN";
  const supported = new Set(settings?.supported ?? BRAND_LANGUAGES.map((l) => l.code));
  return (
    <>
      <PageHeader
        title="Languages and markets"
        description="Write once, then reach people in their own language and currency. Each market is a place you sell, the languages its posts are in, and its currency."
      />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-w-0 flex-col gap-6">
          <section aria-labelledby="markets-title" className="flex flex-col gap-3">
            <h2 id="markets-title" className="flex items-center gap-2 text-base font-semibold">
              <Globe2 aria-hidden="true" className="size-5" />
              Where you sell
            </h2>
            {markets.length === 0 ? (
              <Card className="p-5">
                <EmptyState title="No markets yet">Add the places you sell in, such as all of India, Tamil Nadu or Dubai.</EmptyState>
              </Card>
            ) : (
              <ul className="flex flex-col gap-3" data-testid="markets">
                {markets.map((m) => (
                  <li key={m.id}>
                    <Card className="flex flex-col gap-2 p-4">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="text-[0.9375rem] font-semibold">{marketName(m, nameOf)}</h3>
                        <Badge tone={STATUS_TONE[m.status]}>{STATUS_WORDS[m.status]}</Badge>
                        <Badge tone="neutral">{m.currency}</Badge>
                      </div>
                      <p className="flex flex-wrap items-center gap-1.5 text-[0.8125rem] text-fg-muted">
                        <MapPin aria-hidden="true" className="size-4" />
                        {m.places.length ? m.places.map((p) => placeLabel(p, nameOf)).join(", ") : `All of ${nameOf(m.country)}`}
                      </p>
                      <p className="flex flex-wrap items-center gap-1.5 text-[0.8125rem] text-fg-muted">
                        <Languages aria-hidden="true" className="size-4" />
                        {m.languages.length
                          ? m.languages.map(languageLabel).join(", ")
                          : canMarkets
                            ? "No languages yet: tick one so posts can be written for this market."
                            : "No languages yet, so no posts are written for this market."}
                      </p>
                      {canMarkets ? (
                        <MoreFields label="Change">
                          <ActionForm action={saveMarket.bind(null, org, brand, m.id)} submitLabel="Save market" className="flex flex-col gap-3">
                            <MarketFields market={m as Market} languages={chosen} />
                          </ActionForm>
                        </MoreFields>
                      ) : null}
                    </Card>
                  </li>
                ))}
              </ul>
            )}
            {canMarkets ? (
              <Card className="flex flex-col gap-3 p-4">
                <h3 className="text-[0.9375rem] font-semibold">Add a market</h3>
                <ActionForm action={addMarket.bind(null, org, brand)} submitLabel="Add market" resetOnSuccess className="flex flex-col gap-3">
                  {/* A new market starts in the main language; it needs at least one. */}
                  <MarketFields languages={chosen} main={chosen.includes(main) ? main : chosen[0]} />
                </ActionForm>
              </Card>
            ) : null}
          </section>
        </div>
        <aside className="flex min-w-0 flex-col gap-3" aria-labelledby="languages-title">
          <Card className="flex flex-col gap-3 p-4">
            <h2 id="languages-title" className="flex items-center gap-2 text-base font-semibold">
              <Languages aria-hidden="true" className="size-5" />
              Your languages
            </h2>
            <p className="text-[0.8125rem] text-fg-muted">
              Posts are written in your main language first. Once approved, each one can have a version in your other languages, or for a market, checked so no price,
              number or brand name changes by accident.
            </p>
            {canLanguages ? (
              <ActionForm action={saveLanguages.bind(null, org, brand)} submitLabel="Save languages" className="flex flex-col gap-3">
                <fieldset className="min-w-0">
                  <legend className="mb-2 text-[0.8125rem] font-medium text-fg">Languages you write in</legend>
                  <div className="mos-chips">
                    {BRAND_LANGUAGES.filter((l) => supported.has(l.code)).map((l) => (
                      <label key={l.code} className="mos-chip">
                        <input type="checkbox" name="languages" value={l.code} defaultChecked={chosen.includes(l.code)} />
                        {languageLabel(l.code)}
                      </label>
                    ))}
                  </div>
                </fieldset>
                <Field id="main_language" label="Main language" hint="The one your posts are first written in.">
                  <Select id="main_language" name="main_language" defaultValue={main}>
                    {BRAND_LANGUAGES.filter((l) => supported.has(l.code)).map((l) => (
                      <option key={l.code} value={l.code}>
                        {languageLabel(l.code)}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="glossary" label="Words never translated" hint="One per line, a note after a dash: Skyways - our name.">
                  <Textarea id="glossary" name="glossary" rows={4} defaultValue={glossaryText(settings?.glossary ?? [])} />
                </Field>
              </ActionForm>
            ) : (
              <p className="text-[0.8125rem]">{chosen.map(languageLabel).join(", ")}</p>
            )}
          </Card>
        </aside>
      </div>
    </>
  );
}

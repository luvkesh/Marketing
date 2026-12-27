"use client";

import { AdPreview, CurrencyPicker, Field, InlineAlert, Input, Select, Textarea } from "@mos/ui";
import { useState } from "react";

import { LanguageChips } from "@/components/language-chips";
import { MoreFields } from "@/components/more-fields";
import { PlacePicker } from "@/components/place-picker";
import { countryName } from "@/lib/countries";
import { type AdRules, adGaps, defaultObjective, linkHost, madeHere, OBJECTIVE_WORDS, objectiveName, objectiveOrder, suggestedKpi } from "@/lib/ads";
import { KPI_WORDS, kpiName } from "@/lib/kpi-names";

import { DecisionFields } from "./decision-fields";

export interface DraftAccount {
  id: string;
  label: string;
  rules: AdRules;
}

export interface DraftCreative {
  id: string;
  label: string;
  /** The words the ad shows (the adaptation's `text`). */
  text: string;
  /** Addresses of its pictures, first first. */
  images: string[];
}

const HERO_IDEA =
  "This post is doing much better than the brand's usual posts; paid reach for it should do better than for other creative.";

/**
 * The fields of a new paid campaign. The aim and the number that judges it are picked from
 * what the chosen ad account's platform takes, and a preview shows the ad as it may look
 * with what is missing before it can be made. Only the lists and the preview live here; the
 * API checks everything again when the draft is saved and at launch.
 */
export function DraftFields({
  accounts,
  creatives,
  creative: firstCreative,
  brandName,
  currency,
  country = "IN",
  firstDay,
  fromHero,
}: {
  accounts: DraftAccount[];
  creatives: DraftCreative[];
  creative?: string;
  brandName: string;
  currency: string;
  /** The business's country: the ads start there, not in India. */
  country?: string;
  firstDay: string;
  fromHero: boolean;
}) {
  const [accountId, setAccountId] = useState(accounts[0]?.id ?? "");
  const account = accounts.find((a) => a.id === accountId) ?? accounts[0];
  const rules = account?.rules;
  const [creativeId, setCreativeId] = useState(firstCreative ?? creatives[0]?.id ?? "");
  const creative = creatives.find((c) => c.id === creativeId);
  const [link, setLink] = useState("");
  const [objective, setObjective] = useState(rules ? defaultObjective(rules) : "");
  const kpis = rules?.kpis ?? [];
  const [kpi, setKpi] = useState(suggestedKpi(objective, kpis));
  const [kpiPicked, setKpiPicked] = useState(false);

  const pickAccount = (id: string) => {
    setAccountId(id);
    const next = accounts.find((a) => a.id === id)?.rules;
    if (!next) return;
    // Keep the aim when the new platform takes it too; else start on its default.
    const aim = next.objectives.includes(objective) ? objective : defaultObjective(next);
    setObjective(aim);
    if (!kpiPicked || !next.kpis.includes(kpi)) setKpi(suggestedKpi(aim, next.kpis));
  };
  const pickObjective = (aim: string) => {
    setObjective(aim);
    if (!kpiPicked) setKpi(suggestedKpi(aim, kpis));
  };

  const makesAd = rules?.ad_objectives.includes(objective) ?? false;
  // Languages are offered only where the platform takes them (Google ad groups do not).
  const takesLanguages = rules?.audience_fields.includes("languages") ?? true;
  const gaps = makesAd ? adGaps(creative, link) : [];
  const host = linkHost(link);
  const aimWords = OBJECTIVE_WORDS[objective];

  return (
    <>
      <Field id="name" label="Name">
        <Input id="name" name="name" required maxLength={100} placeholder="Monsoon hill stations" />
      </Field>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field id="integration_account_id" label="Ad account">
              <Select
                id="integration_account_id"
                name="integration_account_id"
                value={accountId}
                onChange={(e) => pickAccount(e.target.value)}
              >
                {accounts.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field id="adaptation_id" label="Ad content" hint="An approved post, adapted for this channel in the Studio.">
              <Select id="adaptation_id" name="adaptation_id" value={creativeId} onChange={(e) => setCreativeId(e.target.value)}>
                {creatives.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field
              id="objective"
              label="What the ads should achieve"
              hint={aimWords?.explanation}
            >
              <Select id="objective" name="objective" value={objective} onChange={(e) => pickObjective(e.target.value)}>
                {objectiveOrder(rules?.objectives ?? []).map((o) => (
                  <option key={o} value={o}>
                    {objectiveName(o)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field
              id="kpi_key"
              label="Number that judges it"
              hint={KPI_WORDS[kpi]?.explanation ?? "Worked out from the campaign's own spend, views and clicks."}
            >
              <Select
                id="kpi_key"
                name="kpi_key"
                value={kpi}
                onChange={(e) => {
                  setKpi(e.target.value);
                  setKpiPicked(true);
                }}
              >
                {kpis.map((k) => (
                  <option key={k} value={k}>
                    {kpiName(k, k.toUpperCase())}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <p className="text-[0.8125rem] text-fg-muted" data-testid="made-here">
            {rules ? madeHere(rules, objective) : null}
          </p>
          <Field
            id="destination_url"
            label="Where the ad links to"
            hint={makesAd ? "An https:// address: the ad needs one." : "An https:// address (optional for this aim)."}
          >
            <Input
              id="destination_url"
              name="destination_url"
              type="url"
              maxLength={2000}
              placeholder="https://"
              value={link}
              onChange={(e) => setLink(e.target.value)}
              required={makesAd}
            />
          </Field>
          <Field id="hypothesis" label="The idea behind it" hint="What you expect these ads to do, in a sentence or two.">
            <Textarea
              id="hypothesis"
              name="hypothesis"
              required
              maxLength={2000}
              rows={2}
              defaultValue={fromHero ? HERO_IDEA : undefined}
            />
          </Field>
        </div>
        <section aria-labelledby="ad-preview-title" className="flex flex-col gap-2" data-testid="ad-preview">
          <h3 id="ad-preview-title" className="text-sm font-medium">
            Preview
          </h3>
          {makesAd ? (
            <>
              <AdPreview name={brandName} text={creative?.text ?? ""} image={creative?.images[0]} host={host} />
              {gaps.length ? (
                <InlineAlert tone="warning" title="Before it can launch">
                  <ul className="list-disc pl-4" data-testid="ad-gaps">
                    {gaps.map((g) => (
                      <li key={g}>{g}</li>
                    ))}
                  </ul>
                </InlineAlert>
              ) : (
                <p className="text-[0.8125rem] text-success" data-testid="ad-ready">
                  The ad has what it needs.
                </p>
              )}
              <p className="text-[0.75rem] text-fg-muted">
                A guide to how it may look in a feed. The platform crops the picture and lays the ad out for each place it
                shows it.
              </p>
            </>
          ) : (
            <p className="text-[0.8125rem] text-fg-muted" data-testid="no-preview">
              No preview for this aim: its ads are written on the platform, not made here from the post.
            </p>
          )}
        </section>
      </div>
      <MoreFields label="Who sees the ads">
        <PlacePicker
          name="locations"
          legend="Where people see the ads"
          country={country}
          hint={
            country === "IN"
              ? "Countries, Indian states or cities. Pick a state or a city instead of all of India to promote locally."
              : `Starts with all of ${countryName(country, "en-IN")}. Add or remove countries. States and cities can be picked for India only for now.`
          }
        />
        {takesLanguages ? (
          // Keyed by the account so a switch back from a platform without languages starts on English again.
          <LanguageChips key={accountId} name="languages" legend="Languages they speak (optional)" defaultValues={["en"]} />
        ) : (
          <p className="text-[0.8125rem] text-fg-muted" data-testid="no-languages">
            {rules?.name ?? "This platform"} does not take languages here: its ads reach people whatever language they speak.
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-4">
          <Field id="age_min" label="Youngest age">
            <Input id="age_min" name="age_min" type="number" min={13} max={65} defaultValue="18" />
          </Field>
          <Field id="age_max" label="Oldest age" hint="65 means 65 and over.">
            <Input id="age_max" name="age_max" type="number" min={13} max={65} defaultValue="65" />
          </Field>
        </div>
      </MoreFields>
      <div className="grid gap-3 sm:grid-cols-5">
        <Field id="budget_kind" label="Budget">
          <Select id="budget_kind" name="budget_kind" defaultValue="daily">
            {(rules?.budget_kinds ?? ["daily", "lifetime"]).map((k) => (
              <option key={k} value={k}>
                {k === "daily" ? "Each day" : "In total"}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="budget" label="Amount">
          <Input id="budget" name="budget" required inputMode="decimal" maxLength={20} placeholder="2000" />
        </Field>
        <Field id="currency" label="Currency" hint="The ad account's own.">
          <CurrencyPicker id="currency" name="currency" defaultValue={currency} />
        </Field>
        <Field id="first_day" label="First day">
          <Input id="first_day" name="first_day" type="date" required defaultValue={firstDay} />
        </Field>
        <Field id="last_day" label="Last day">
          <Input id="last_day" name="last_day" type="date" required />
        </Field>
      </div>
      {/* What a day may spend past its daily budget, so the form's limit counts it too. */}
      <input type="hidden" name="day_most" value={(rules?.day_most ?? [1, 1]).join("/")} />
      {rules ? (
        <p className="text-[0.8125rem] text-fg-muted" data-testid="settling-note">
          {rules.name} settles in for the first {rules.learning_days} days after launch: until then only a pause or a
          resume changes the campaign, so one of {rules.learning_days} days or fewer can only be paused or resumed.
        </p>
      ) : null}
      <DecisionFields prefix="launch_" kpi={kpi} refs={`kpi:${kpi}`} kpis={kpis} />
    </>
  );
}

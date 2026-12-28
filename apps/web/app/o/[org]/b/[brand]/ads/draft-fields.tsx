"use client";

import { AdPreview, CurrencyPicker, Field, InlineAlert, Input, OptionTiles, Select, Textarea } from "@mos/ui";
import { useState } from "react";

import { Art } from "@/components/art";
import type { ArtName } from "@/lib/art";
import { LanguageChips } from "@/components/language-chips";
import { MoreFields } from "@/components/more-fields";
import { PlacePicker } from "@/components/place-picker";
import { countryName } from "@/lib/countries";
import {
  type AdRules,
  adGaps,
  DESTINATION_WORDS,
  type Destination,
  defaultObjective,
  destinationObjective,
  destinationsOffered,
  FORM_BUTTON_WORDS,
  FORM_FIELD_WORDS,
  linkHost,
  madeHere,
  OBJECTIVE_WORDS,
  objectiveName,
  objectiveOrder,
  objectivesFor,
  suggestedKpi,
} from "@/lib/ads";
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
  hasWhatsApp = false,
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
  /** Whether the brand has a WhatsApp number connected (a chat ad opens it). */
  hasWhatsApp?: boolean;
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

  const [destination, setDestination] = useState<Destination>("website");
  const offered = rules ? destinationsOffered(rules) : (["website"] as Destination[]);

  const pickAccount = (id: string) => {
    setAccountId(id);
    const next = accounts.find((a) => a.id === id)?.rules;
    if (!next) return;
    // Keep where the ads send people when the new platform makes such ads; else a website.
    const where = destinationsOffered(next).includes(destination) ? destination : "website";
    setDestination(where);
    // Keep the aim when the new platform takes it too; else start on its default.
    const takes = where === "website" ? next.objectives : objectivesFor(next, where);
    const aim = takes.includes(objective) ? objective : destinationObjective(next, where);
    setObjective(aim);
    if (!kpiPicked || !next.kpis.includes(kpi)) setKpi(suggestedKpi(aim, next.kpis));
  };
  const pickDestination = (where: Destination) => {
    setDestination(where);
    if (!rules || where === "website") return;
    if (objectivesFor(rules, where).includes(objective)) return;
    const aim = destinationObjective(rules, where);
    setObjective(aim);
    if (!kpiPicked) setKpi(suggestedKpi(aim, kpis));
  };
  const pickObjective = (aim: string) => {
    setObjective(aim);
    if (!kpiPicked) setKpi(suggestedKpi(aim, kpis));
  };

  const makesAd = rules ? objectivesFor(rules, destination).includes(objective) : false;
  const aims = destination === "website" ? (rules?.objectives ?? []) : rules ? objectivesFor(rules, destination) : [];
  const [formButton, setFormButton] = useState("SIGN_UP");
  // Languages are offered only where the platform takes them (Google ad groups do not).
  const takesLanguages = rules?.audience_fields.includes("languages") ?? true;
  const gaps = makesAd ? adGaps(creative, destination === "website" ? link : "https://chat.example") : [];
  if (makesAd && destination === "whatsapp" && !hasWhatsApp) gaps.push("Connect your WhatsApp number first: the ad opens a chat with it.");
  const host = destination === "whatsapp" ? "WhatsApp" : destination === "lead_form" ? "Form on Facebook and Instagram" : linkHost(link);
  const action = destination === "whatsapp" ? "Send message" : destination === "lead_form" ? FORM_BUTTON_WORDS[formButton] : null;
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
                {objectiveOrder(aims).map((o) => (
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
            {rules ? madeHere(rules, objective, destination) : null}
          </p>
          {offered.length > 1 ? (
            <OptionTiles
              name="destination"
              legend="Where the ad takes people"
              value={destination}
              onValueChange={(v) => pickDestination(v as Destination)}
              options={offered.map((d) => ({
                value: d,
                label: DESTINATION_WORDS[d].label,
                hint: DESTINATION_WORDS[d].hint,
                icon: <Art name={DESTINATION_WORDS[d].art} size={40} />,
              }))}
            />
          ) : (
            <input type="hidden" name="destination" value="website" />
          )}
          {destination === "website" ? (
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
          ) : null}
          {destination === "whatsapp" ? <ChatFields hasWhatsApp={hasWhatsApp} /> : null}
          {destination === "lead_form" ? <FormFields button={formButton} onButton={setFormButton} /> : null}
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
              <AdPreview name={brandName} text={creative?.text ?? ""} image={creative?.images[0]} host={host} action={action} />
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

/** A chat ad's opening: the brand's greeting and up to three questions people can tap. */
function ChatFields({ hasWhatsApp }: { hasWhatsApp: boolean }) {
  return (
    <div className="flex flex-col gap-3" data-testid="chat-fields">
      {hasWhatsApp ? null : (
        <InlineAlert tone="warning" title="Connect your WhatsApp number">
          The ad opens a chat with your WhatsApp number, so connect it in Connected accounts before the ad can launch. You
          can save the draft now.
        </InlineAlert>
      )}
      <Field id="chat_greeting" label="Greeting" hint="The first words people see in the chat, from you.">
        <Textarea
          id="chat_greeting"
          name="chat_greeting"
          required
          maxLength={300}
          rows={2}
          placeholder="Hi! Ask us anything about this offer."
        />
      </Field>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium">Questions people can tap (optional)</legend>
        <p className="text-[0.8125rem] text-fg-muted">Up to three. The chat starts with the one they tap.</p>
        <div className="grid max-w-xl gap-2">
          {[1, 2, 3].map((n) => (
            <Input key={n} name="chat_question" aria-label={`Question ${n}`} maxLength={80} placeholder={n === 1 ? "What does it cost?" : ""} />
          ))}
        </div>
      </fieldset>
    </div>
  );
}

/** A picture for each detail a form asks for. */
const FORM_FIELD_ART: Record<string, ArtName> = { full_name: "contact", phone: "smartphone", email: "mail", city: "building" };

/** The form inside a form ad: what it asks, the brand's privacy page and what people see after. */
function FormFields({ button, onButton }: { button: string; onButton: (b: string) => void }) {
  return (
    <div className="flex flex-col gap-3" data-testid="form-fields">
      <OptionTiles
        multiple
        name="form_field"
        legend="What the form asks for"
        defaultValue={["full_name", "phone"]}
        options={Object.entries(FORM_FIELD_WORDS).map(([value, label]) => ({
          value,
          label,
          hint: "Filled in from their profile.",
          icon: <Art name={FORM_FIELD_ART[value] ?? "contact"} size={32} />,
        }))}
      />
      <p className="text-[0.8125rem] text-fg-muted">A phone number or an email address is needed, so you can reach them.</p>
      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium">Your own questions (optional)</legend>
        <div className="grid gap-2 sm:grid-cols-3">
          {[1, 2, 3].map((n) => (
            <Input
              key={n}
              name="form_question"
              aria-label={`Your question ${n}`}
              maxLength={80}
              placeholder={n === 1 ? "When do you want to travel?" : ""}
            />
          ))}
        </div>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field id="form_privacy_url" label="Your privacy policy" hint="Every form links to one: an https:// address.">
          <Input id="form_privacy_url" name="form_privacy_url" type="url" required maxLength={2000} placeholder="https://" />
        </Field>
        <Field id="form_button" label="The ad's button">
          <Select id="form_button" name="form_button" value={button} onChange={(e) => onButton(e.target.value)}>
            {Object.entries(FORM_BUTTON_WORDS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <Field id="form_thank_you" label="After they send it" hint="What people see once the form is sent.">
        <Input id="form_thank_you" name="form_thank_you" required maxLength={500} placeholder="Thanks! We will call you today." />
      </Field>
      <Field
        id="form_consent"
        label="Ask to send offers (optional)"
        hint="Shown as a box people may tick. It is never ticked for them, and only a ticked box counts as a yes."
      >
        <Input id="form_consent" name="form_consent" maxLength={500} placeholder="Send me offers on WhatsApp" />
      </Field>
      <Field id="form_consent_channel" label="Offers go by" hint="A tick is a yes for this one way of reaching them only.">
        <Select id="form_consent_channel" name="form_consent_channel" defaultValue="whatsapp">
          <option value="whatsapp">WhatsApp, to the phone number they give</option>
          <option value="email">Email, to the address they give</option>
        </Select>
      </Field>
    </div>
  );
}

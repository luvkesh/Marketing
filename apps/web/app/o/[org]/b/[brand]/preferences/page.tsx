import { CurrencyPicker, Button, Card, Field, Input, PageHeader, Select } from "@mos/ui";
import { cookies } from "next/headers";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import { CountryField } from "@/components/country-field";
import { ThemePicker } from "@/components/theme-picker";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { callingCode, countryChoices, countryName } from "@/lib/countries";
import { currencyNames, formatDay, LOCALES, translator } from "@/lib/i18n";
import { count } from "@/lib/numbers";
import { PENDING_CODE_COOKIE, currencyName } from "@/lib/preferences";
import { preferences } from "@/lib/preferences-server";
import { can, canOrgWide, rightsIn } from "@/lib/roles";

import {
  cancelPhoneCode,
  confirmPhoneCode,
  removePhone,
  resetTwoStep,
  sendPhoneCode,
  setCountry,
  setCurrency,
  setLanguage,
  setName,
} from "./actions";
import { TimeZoneCard } from "./time-zone-card";


/**
 * Preferences (localized, backlog 9.4.1): the person's theme and language, kept in this
 * browser, and the organization's default currency and country, kept by the API.
 */
export default async function Preferences({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/preferences`;
  const { theme, locale } = await preferences();
  const t = translator(locale);
  const client = await api(base);
  const [me, organization, twoStep, secondStep] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r, base)),
    // Two-step sign-in is the person's own; a provider hiccup hides the card, not the page.
    client.GET("/api/v1/me/two-step").then((r) => r.data ?? null),
    client.GET("/api/v1/me/second-step").then((r) => r.data ?? null),
  ]);
  // Text and WhatsApp codes this deployment can send, and a code waiting to be typed back.
  const channels = secondStep?.channels ?? [];
  const [pendingChannel, , pendingTo] = ((await cookies()).get(PENDING_CODE_COOKIE)?.value ?? "").split(":");
  const rights = rightsIn(me, org);
  // Currency and country are the whole business's: not for someone limited to some brands (t2-09).
  const orgWide = canOrgWide(me, org, "org.update");
  const readonlyKey = (field: "currency" | "country") =>
    can(rights, "org.update") ? (`prefs.${field}.readonly.brands` as const) : (`prefs.${field}.readonly` as const);
  const currency = organization.default_currency;
  const country = organization.country;
  const code = callingCode(country);

  return (
    <>
      <PageHeader title={t("prefs.title")} description={t("prefs.description")} />
      <div className="flex max-w-3xl flex-col gap-4">
        <Card className="flex flex-col gap-3" role="region" aria-label={t("prefs.name.title")}>
          <h2 className="text-base font-semibold">{t("prefs.name.title")}</h2>
          <p className="text-sm text-fg-muted">{t("prefs.name.body", { email: me.email })}</p>
          <ActionForm
            action={setName.bind(null, org, brand)}
            submitLabel={t("prefs.save")}
            pendingLabel={t("prefs.saving")}
            variant="secondary"
          >
            <Field id="my-name" label={t("prefs.name.field")}>
              <Input
                id="my-name"
                name="name"
                defaultValue={me.name ?? ""}
                maxLength={80}
                autoComplete="name"
                className="max-w-xs"
              />
            </Field>
          </ActionForm>
        </Card>

        <Card className="flex flex-col gap-3" role="region" aria-label={t("prefs.theme.title")}>
          <h2 className="text-base font-semibold">{t("prefs.theme.title")}</h2>
          <p className="text-sm text-fg-muted">{t("prefs.theme.body")}</p>
          <div>
            <ThemePicker
              initial={theme}
              labels={{
                label: t("theme.label"),
                auto: t("theme.auto"),
                light: t("theme.light"),
                dark: t("theme.dark"),
                // No hint under the switch: it showed only for System, so the card changed
                // height with each choice (r4 left item). The card's line says what System does.
              }}
            />
          </div>
        </Card>

        <Card className="flex flex-col gap-3" role="region" aria-label={t("prefs.language.title")}>
          <h2 className="text-base font-semibold">{t("prefs.language.title")}</h2>
          <p className="text-sm text-fg-muted">{t("prefs.language.body")}</p>
          <ActionForm
            action={setLanguage.bind(null, org, brand)}
            submitLabel={t("prefs.save")}
            pendingLabel={t("prefs.saving")}
            variant="secondary"
          >
            <Field id="locale" label={t("prefs.language.field")}>
              <Select id="locale" name="locale" defaultValue={locale} className="max-w-xs">
                {LOCALES.map((option) => (
                  <option key={option} value={option} lang={option}>
                    {t(`locale.${option}`)}
                  </option>
                ))}
              </Select>
            </Field>
          </ActionForm>
          <p className="text-[0.8125rem] text-fg-muted">{t("prefs.language.preview")}</p>
        </Card>

        {twoStep?.available || channels.length > 0 ? (
          <Card className="flex flex-col gap-4" role="region" aria-label={t("prefs.two_step.title")}>
            <div className="flex items-start gap-4">
              <Art name="shield-check" size={56} />
              <div className="flex flex-col gap-1">
                <h2 className="text-base font-semibold">{t("prefs.two_step.title")}</h2>
                <p className="text-sm text-fg-muted">
                  {t(channels.length > 0 ? "prefs.second_step.body" : "prefs.two_step.body")}
                </p>
              </div>
            </div>
            <ul className="flex flex-col divide-y divide-border border-t border-border">
              {!twoStep?.available ? null : twoStep.on && twoStep.since ? (
                <li className="flex items-start gap-4 py-4">
                  <Art name="badge-check" size={40} />
                  <div className="flex flex-col gap-1 pt-2">
                    <h3 className="text-sm font-medium">{t("prefs.second_step.app.title")}</h3>
                    <p className="text-sm text-fg-muted">
                      {t("prefs.two_step.on_since", {
                        date: formatDay(new Date(twoStep.since), locale, await brandTimeZone(org, brand)),
                      })}
                    </p>
                  </div>
                </li>
              ) : (
                <li className="flex items-start gap-4 py-4">
                  <Art name="smartphone" size={40} />
                  <div className="flex flex-col gap-2">
                    <p className="pt-2 text-sm font-medium">{t("prefs.two_step.not_set_up")}</p>
                    <form action="/auth/logout" method="post">
                      <Button type="submit" variant="secondary">
                        {t("prefs.two_step.sign_out")}
                      </Button>
                    </form>
                  </div>
                </li>
              )}
              {channels.map((channel) => {
                const set = secondStep?.methods.find((m) => m.method === channel);
                return (
                  <li key={channel} className="flex items-start gap-4 py-4">
                    {/* WhatsApp's own logo; a text message is generic, so it keeps the speech bubble. */}
                    {channel === "whatsapp" ? (
                      <ChannelLogo channel="whatsapp" size={40} />
                    ) : (
                      <Art name="message-circle" size={40} />
                    )}
                    <div className="flex flex-1 flex-col gap-2">
                      <h3 className="pt-2 text-sm font-medium">{t(`prefs.second_step.${channel}.title`)}</h3>
                      {set ? (
                        <>
                          <p className="text-sm text-fg-muted">
                            {t("prefs.second_step.on_to", { to: set.sent_to ?? "" })}
                          </p>
                          <ActionForm
                            key="remove"
                            action={removePhone.bind(null, org, brand, channel)}
                            submitLabel={t("prefs.second_step.remove")}
                            pendingLabel={t("prefs.second_step.removing")}
                            variant="secondary"
                          />
                        </>
                      ) : pendingChannel === channel ? (
                        <>
                          <ActionForm
                            key="confirm"
                            action={confirmPhoneCode.bind(null, org, brand)}
                            submitLabel={t("prefs.second_step.confirm")}
                            pendingLabel={t("prefs.second_step.confirming")}
                            variant="secondary"
                          >
                            <Field
                              id={`code-${channel}`}
                              label={t("prefs.second_step.code", { to: pendingTo ?? "" })}
                            >
                              <Input
                                id={`code-${channel}`}
                                name="code"
                                inputMode="numeric"
                                autoComplete="one-time-code"
                                pattern="[0-9]{6}"
                                maxLength={6}
                                required
                                className="max-w-[10rem]"
                              />
                            </Field>
                          </ActionForm>
                          <ActionForm
                            key="cancel"
                            action={cancelPhoneCode.bind(null, org, brand)}
                            submitLabel={t("prefs.second_step.other_number")}
                            pendingLabel={t("prefs.second_step.other_number")}
                            variant="secondary"
                          />
                        </>
                      ) : (
                        <>
                          <p className="text-sm text-fg-muted">{t(`prefs.second_step.${channel}.body`)}</p>
                          <ActionForm
                            key="send"
                            action={sendPhoneCode.bind(null, org, brand, channel)}
                            submitLabel={t("prefs.second_step.send")}
                            pendingLabel={t("prefs.second_step.sending")}
                            variant="secondary"
                          >
                            <Field id={`number-${channel}`} label={t("prefs.second_step.number")}>
                              <Input
                                id={`number-${channel}`}
                                name="number"
                                type="tel"
                                inputMode="tel"
                                autoComplete="tel"
                                defaultValue={code ? `+${code} ` : "+"}
                                required
                                className="max-w-xs"
                              />
                            </Field>
                          </ActionForm>
                        </>
                      )}
                    </div>
                  </li>
                );
              })}
              {twoStep?.on && twoStep.since ? (
                <li className="flex items-start gap-4 py-4">
                  <Art name="smartphone" size={40} />
                  <div className="flex flex-col gap-2">
                    <h3 className="text-sm font-medium">{t("prefs.two_step.new_phone.title")}</h3>
                    <p className="text-sm text-fg-muted">{t("prefs.two_step.new_phone.body")}</p>
                    <ActionForm
                      action={resetTwoStep.bind(null, org, brand)}
                      submitLabel={t("prefs.two_step.reset")}
                      pendingLabel={t("prefs.two_step.resetting")}
                      variant="secondary"
                    />
                  </div>
                </li>
              ) : null}
              <li className="flex items-start gap-4 pt-4">
                <Art name="key" size={40} />
                <p className="pt-2 text-sm text-fg-muted">{t("prefs.two_step.lost_phone")}</p>
              </li>
            </ul>
          </Card>
        ) : null}

        <TimeZoneCard
          org={org}
          brand={data(await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path: { org_id: org, brand_id: brand } } }), base)}
          locale={locale}
          me={me}
          current={organization}
        />

        <Card className="flex flex-col gap-3" role="region" aria-label={t("prefs.currency.title")}>
          <h2 className="text-base font-semibold">{t("prefs.currency.title")}</h2>
          <p className="text-sm text-fg-muted">{t("prefs.currency.body", { org: organization.name })}</p>
          {orgWide ? (
            <ActionForm
              action={setCurrency.bind(null, org, brand)}
              submitLabel={t("prefs.save")}
              pendingLabel={t("prefs.saving")}
              variant="secondary"
            >
              <Field id="currency" label={t("prefs.currency.field")}>
                <CurrencyPicker
                  id="currency"
                  name="currency"
                  defaultValue={currency}
                  className="max-w-sm"
                  title={t("prefs.currency.field")}
                  names={currencyNames(locale)}
                  labels={{
                    hint: t("prefs.currency.picker.hint"),
                    search: t("prefs.currency.picker.search"),
                    searchPlaceholder: t("prefs.currency.picker.placeholder"),
                    list: t("prefs.currency.picker.list"),
                    close: t("prefs.currency.picker.close"),
                    foundOne: t("prefs.currency.picker.found_one"),
                    // The picker fills in the number and what was typed.
                    foundMany: t("prefs.currency.picker.found_many", { n: "{n}" }),
                    none: t("prefs.currency.picker.none", { q: "{q}" }),
                  }}
                />
              </Field>
            </ActionForm>
          ) : (
            <p className="text-sm">
              {t(readonlyKey("currency"), { org: organization.name, currency: currencyName(currency, locale) })}
            </p>
          )}
        </Card>
        <Card className="flex flex-col gap-3" role="region" aria-label={t("prefs.country.title")}>
          <h2 className="text-base font-semibold">{t("prefs.country.title")}</h2>
          <p className="text-sm text-fg-muted">{t("prefs.country.body", { org: organization.name })}</p>
          {orgWide ? (
            <ActionForm
              action={setCountry.bind(null, org, brand)}
              submitLabel={t("prefs.save")}
              pendingLabel={t("prefs.saving")}
              variant="secondary"
              className="flex flex-col gap-3"
            >
              {/* The example and the calling code follow the country picked, before it is saved. */}
              <CountryField
                label={t("prefs.country.field")}
                defaultCountry={country}
                choices={countryChoices(country)
                  .map((c) => ({ code: c, name: countryName(c, locale) }))
                  .sort((a, b) => a.name.localeCompare(b.name, locale))}
                example={t("prefs.country.example")}
                hint={t("prefs.country.hint")}
                hintUnknown={t("prefs.country.hint.unknown")}
              />
            </ActionForm>
          ) : (
            <>
              <p className="text-sm text-fg-muted" data-testid="number-example">
                {t("prefs.country.example", { number: count(100000) })}
              </p>
              <p className="text-sm">
              {t(readonlyKey("country"), { org: organization.name, country: countryName(country, locale) })}
              </p>
            </>
          )}
        </Card>
      </div>
    </>
  );
}

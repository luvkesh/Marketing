import { Button, Card, Field, Input, PageHeader, Select } from "@mos/ui";
import { cookies } from "next/headers";

import { ActionForm } from "@/components/action-form";
import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import { ThemePicker } from "@/components/theme-picker";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { callingCode, countryChoices, countryName } from "@/lib/countries";
import { formatDay, LOCALES, translator } from "@/lib/i18n";
import { count } from "@/lib/numbers";
import { CURRENCY_ROLES, PENDING_CODE_COOKIE, currencyChoices, currencyName } from "@/lib/preferences";
import { preferences } from "@/lib/preferences-server";

import {
  cancelPhoneCode,
  confirmPhoneCode,
  removePhone,
  resetTwoStep,
  sendPhoneCode,
  setCountry,
  setCurrency,
  setLanguage,
} from "./actions";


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
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const currency = organization.default_currency;
  const country = organization.country;
  const code = callingCode(country);

  return (
    <>
      <PageHeader title={t("prefs.title")} description={t("prefs.description")} />
      <div className="flex max-w-3xl flex-col gap-4">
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
              }}
            />
          </div>
          <p className="text-[13px] text-fg-muted">{t("theme.auto.hint")}</p>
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
          <p className="text-[13px] text-fg-muted">{t("prefs.language.preview")}</p>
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

        <Card className="flex flex-col gap-3" role="region" aria-label={t("prefs.currency.title")}>
          <h2 className="text-base font-semibold">{t("prefs.currency.title")}</h2>
          <p className="text-sm text-fg-muted">{t("prefs.currency.body", { org: organization.name })}</p>
          {CURRENCY_ROLES.includes(role) ? (
            <ActionForm
              action={setCurrency.bind(null, org, brand)}
              submitLabel={t("prefs.save")}
              pendingLabel={t("prefs.saving")}
              variant="secondary"
            >
              <Field id="currency" label={t("prefs.currency.field")}>
                <Select id="currency" name="currency" defaultValue={currency} className="max-w-xs">
                  {currencyChoices(currency).map((code) => (
                    <option key={code} value={code}>
                      {currencyName(code, locale)}
                    </option>
                  ))}
                </Select>
              </Field>
            </ActionForm>
          ) : (
            <p className="text-sm">
              {t("prefs.currency.readonly", { org: organization.name, currency: currencyName(currency, locale) })}
            </p>
          )}
        </Card>
        <Card className="flex flex-col gap-3" role="region" aria-label={t("prefs.country.title")}>
          <h2 className="text-base font-semibold">{t("prefs.country.title")}</h2>
          <p className="text-sm text-fg-muted">{t("prefs.country.body", { org: organization.name })}</p>
          <p className="text-sm text-fg-muted" data-testid="number-example">
            {t("prefs.country.example", { number: count(100000) })}
          </p>
          {CURRENCY_ROLES.includes(role) ? (
            <ActionForm
              action={setCountry.bind(null, org, brand)}
              submitLabel={t("prefs.save")}
              pendingLabel={t("prefs.saving")}
              variant="secondary"
            >
              <Field
                id="country"
                label={t("prefs.country.field")}
                hint={code ? t("prefs.country.hint", { code }) : t("prefs.country.hint.unknown")}
              >
                <Select id="country" name="country" defaultValue={country} className="max-w-xs">
                  {countryChoices(country)
                    .map((c) => ({ code: c, name: countryName(c, locale) }))
                    .sort((a, b) => a.name.localeCompare(b.name, locale))
                    .map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.name}
                      </option>
                    ))}
                </Select>
              </Field>
            </ActionForm>
          ) : (
            <p className="text-sm">
              {t("prefs.country.readonly", { org: organization.name, country: countryName(country, locale) })}
            </p>
          )}
        </Card>
      </div>
    </>
  );
}

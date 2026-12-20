import { Card, Field, InlineAlert, PageHeader, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { ThemePicker } from "@/components/theme-picker";
import { api, data } from "@/lib/api";
import { callingCode, countryChoices, countryName } from "@/lib/countries";
import { LOCALES, translator } from "@/lib/i18n";
import { count } from "@/lib/numbers";
import { CURRENCY_ROLES, currencyChoices, currencyName } from "@/lib/preferences";
import { preferences } from "@/lib/preferences-server";

import { setCountry, setCurrency, setLanguage } from "./actions";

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
  const [me, organization] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r, base)),
  ]);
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
          <InlineAlert tone="info" title={t("prefs.language.preview")} />
        </Card>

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

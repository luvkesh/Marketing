import { Card, Field, InlineAlert, PageHeader, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { ThemePicker } from "@/components/theme-picker";
import { TwoStepCard } from "@/components/two-step-card";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { formatDay, LOCALES, translator } from "@/lib/i18n";
import { CURRENCY_ROLES, currencyChoices, currencyName } from "@/lib/preferences";
import { preferences } from "@/lib/preferences-server";

import { confirmTwoStep, setCurrency, setLanguage, startTwoStep, turnOffTwoStep } from "./actions";

/**
 * Preferences (localized, backlog 9.4.1): the person's theme and language, kept in this
 * browser, and the organization's default currency, kept by the API.
 */
export default async function Preferences({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/preferences`;
  const { theme, locale } = await preferences();
  const t = translator(locale);
  const client = await api(base);
  const [me, organization, twoStep] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, base)),
    client.GET("/api/v1/orgs/{org_id}", { params: { path: { org_id: org } } }).then((r) => data(r, base)),
    // Two-step sign-in is the person's own; a provider hiccup hides the card, not the page.
    client.GET("/api/v1/me/two-step").then((r) => r.data ?? null),
  ]);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const currency = organization.default_currency;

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

        {twoStep?.available ? (
          <TwoStepCard
            on={twoStep.on}
            since={
              twoStep.since
                ? t("prefs.two_step.on_since", { date: formatDay(new Date(twoStep.since), locale, await brandTimeZone(org, brand)) })
                : null
            }
            requiredForEveryone={twoStep.required_for_everyone}
            neededForSensitive={twoStep.needed_for_sensitive && ["owner", "admin"].includes(role)}
            start={startTwoStep.bind(null, org, brand)}
            confirm={confirmTwoStep.bind(null, org, brand)}
            turnOff={turnOffTwoStep.bind(null, org, brand)}
            labels={{
              title: t("prefs.two_step.title"),
              body: t("prefs.two_step.body"),
              onForEveryone: t("prefs.two_step.on_for_everyone"),
              neededForSensitive: t("prefs.two_step.needed_for_sensitive"),
              start: t("prefs.two_step.start"),
              starting: t("prefs.two_step.starting"),
              scan: t("prefs.two_step.scan"),
              qrAlt: t("prefs.two_step.qr_alt"),
              typeInstead: t("prefs.two_step.type_instead"),
              code: t("prefs.two_step.code"),
              codeHint: t("prefs.two_step.code_hint"),
              confirm: t("prefs.two_step.confirm"),
              confirming: t("prefs.two_step.confirming"),
              cancel: t("prefs.two_step.cancel"),
              turnOff: t("prefs.two_step.turn_off"),
              turningOff: t("prefs.two_step.turning_off"),
              turnOffHint: t("prefs.two_step.turn_off_hint"),
              expires: t("prefs.two_step.expires"),
            }}
          />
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
      </div>
    </>
  );
}

import { Card, Field, Select } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { timeZoneOptions } from "@/lib/budgets";
import { countryName, zoneFor } from "@/lib/countries";
import { type Locale, translator } from "@/lib/i18n";
import { can, rightsIn } from "@/lib/roles";

import { setTimeZone } from "./actions";

/**
 * The brand's time zone (PATCH /orgs/{o}/brands/{b}, `brand.manage`): the clock its calendar,
 * posting times and daily tasks use. People who cannot change it see it.
 */
export function TimeZoneCard({
  org,
  brand,
  locale,
  me,
  current,
}: {
  org: string;
  brand: { id: string; name: string; timezone: string };
  locale: Locale;
  me: { memberships: { organization_id: string; role: string }[] };
  current: { country: string };
}) {
  const t = translator(locale);
  const zone = brand.timezone;
  const usual = zoneFor(current.country);
  return (
    <Card className="flex flex-col gap-3" role="region" aria-label={t("prefs.zone.title")}>
      <h2 className="text-base font-semibold">{t("prefs.zone.title")}</h2>
      <p className="text-sm text-fg-muted">{t("prefs.zone.body", { brand: brand.name })}</p>
      {can(rightsIn(me, org), "brand.manage") ? (
        <ActionForm
          action={setTimeZone.bind(null, org, brand.id)}
          submitLabel={t("prefs.save")}
          pendingLabel={t("prefs.saving")}
          variant="secondary"
        >
          <Field
            id="timezone"
            label={t("prefs.zone.field")}
            hint={
              usual !== zone && usual !== "UTC"
                ? t("prefs.zone.hint", { country: countryName(current.country, locale), zone: usual })
                : undefined
            }
          >
            <Select id="timezone" name="timezone" defaultValue={zone} className="max-w-sm">
              {timeZoneOptions(zone).map((z) => (
                <option key={z.value} value={z.value}>
                  {z.label}
                </option>
              ))}
            </Select>
          </Field>
        </ActionForm>
      ) : (
        <p className="text-sm">{t("prefs.zone.readonly", { brand: brand.name, zone })}</p>
      )}
    </Card>
  );
}

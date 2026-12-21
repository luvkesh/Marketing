import type { Schemas } from "@mos/api-client";
import { Badge, Card, Field, Select, Textarea } from "@mos/ui";
import { CircleCheck, CircleX, Languages } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { MoreFields } from "@/components/more-fields";
import { editable, fieldLabel } from "@/lib/adaptation";
import { countryName } from "@/lib/countries";
import { CHECK_WORDS, isRtl, languageLabel, marketName } from "@/lib/languages";

import { decideTranslation, writeTranslation } from "./actions";

type Translation = Schemas["TranslationOut"];
type Market = Schemas["MarketOut"];

const STATUS = {
  draft: { label: "Waiting for review", tone: "warning" },
  approved: { label: "Approved", tone: "success" },
  rejected: { label: "Sent back", tone: "danger" },
  superseded: { label: "Replaced", tone: "neutral" },
} as const;

const nameOf = (c: string) => countryName(c, "en-IN");

/**
 * Other languages and markets of approved content (backlog H.6.4, L.3): each language or
 * market's newest version with its checks, a form to write one, and approve or send back
 * for reviewers. The API refuses a version the checks failed and a reviewer who wrote it.
 */
export function TranslationsPanel({
  org,
  brand,
  adaptation,
  translations,
  languages,
  mainLanguage,
  markets,
  canWrite,
  canApprove,
}: {
  org: string;
  brand: string;
  adaptation: { id: string; copy: Record<string, string | string[]> };
  translations: Translation[];
  languages: string[];
  mainLanguage: string | null;
  markets: Market[];
  canWrite: boolean;
  canApprove: boolean;
}) {
  const fields = Object.keys(adaptation.copy);
  const marketOf = Object.fromEntries(markets.map((m) => [m.id, m]));
  // The newest version of each language and market (the list comes newest first in each).
  const newest = new Map<string, Translation>();
  for (const t of translations) {
    const key = `${t.language}|${t.market_id ?? ""}`;
    if (!newest.has(key)) newest.set(key, t);
  }
  const targets = [
    ...languages.filter((l) => l !== mainLanguage).map((l) => ({ value: `${l}|`, label: languageLabel(l) })),
    ...markets
      .filter((m) => m.status !== "exited")
      .flatMap((m) =>
        m.languages
          .filter((l) => languages.includes(l))
          .map((l) => ({ value: `${l}|${m.id}`, label: `${marketName(m, nameOf)}: ${languageLabel(l)}, prices in ${m.currency}` })),
      ),
  ];
  return (
    <Card className="flex flex-col gap-3" data-testid="translations">
      <h2 className="flex items-center gap-2 font-medium">
        <Languages aria-hidden="true" className="size-5" />
        Other languages and markets
      </h2>
      {languages.length === 0 ? (
        <p className="text-[13px] text-fg-muted">
          Choose your languages and markets on{" "}
          <Link className="text-accent underline-offset-4 hover:underline" href={`/o/${org}/b/${brand}/languages`}>
            Languages and markets
          </Link>{" "}
          to write this post for other languages and places.
        </p>
      ) : null}
      {[...newest.values()].map((t) => {
        const market = t.market_id ? marketOf[t.market_id] : undefined;
        const checks = (t.checks.checks ?? {}) as Record<string, string[]>;
        return (
          <section key={t.id} className="flex flex-col gap-2 border-t border-border pt-3" aria-label={languageLabel(t.language)}>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-[14px] font-semibold">
                {market ? `${marketName(market, nameOf)}, ${languageLabel(t.language)}` : languageLabel(t.language)}
              </h3>
              <Badge tone={STATUS[t.status as keyof typeof STATUS]?.tone ?? "neutral"}>{STATUS[t.status as keyof typeof STATUS]?.label ?? t.status}</Badge>
              {market ? <Badge tone="neutral">{market.currency}</Badge> : null}
              <span className="text-[12px] text-fg-muted">Version {t.version}</span>
            </div>
            <dl className="flex flex-col gap-1 text-[13px]" dir={isRtl(t.language) ? "rtl" : undefined} lang={t.language}>
              {Object.entries(t.copy as Record<string, string | string[]>).map(([f, v]) => (
                <div key={f}>
                  <dt className="text-[12px] text-fg-muted">{fieldLabel(f)}</dt>
                  <dd className="whitespace-pre-line">{Array.isArray(v) ? v.join("\n") : v}</dd>
                </div>
              ))}
            </dl>
            <ul className="flex flex-col gap-1 text-[13px]" aria-label="Checks">
              {Object.entries(checks).map(([name, found]) => (
                <li key={name} className="flex items-start gap-1.5">
                  {found.length ? (
                    <CircleX aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-danger" />
                  ) : (
                    <CircleCheck aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-success" />
                  )}
                  <span>
                    {CHECK_WORDS[name] ?? name}
                    {found.length ? <span className="text-fg-muted">: {found.join("; ")}</span> : null}
                  </span>
                </li>
              ))}
            </ul>
            {t.decision_note ? <p className="text-[13px] text-fg-muted">Note: {t.decision_note}</p> : null}
            {canApprove && t.status === "draft" ? (
              <div className="flex flex-wrap items-start gap-2">
                {t.checks.passed ? (
                  <ActionForm action={decideTranslation.bind(null, org, brand, adaptation.id, t.id, "approve")} submitLabel="Approve" />
                ) : null}
                <MoreFields label="Send back">
                  <ActionForm
                    action={decideTranslation.bind(null, org, brand, adaptation.id, t.id, "reject")}
                    submitLabel="Send back"
                    variant="secondary"
                    className="flex flex-col gap-2"
                  >
                    <Field id={`note-${t.id}`} label="What to change">
                      <Textarea id={`note-${t.id}`} name="note" rows={2} required maxLength={2000} />
                    </Field>
                  </ActionForm>
                </MoreFields>
              </div>
            ) : null}
          </section>
        );
      })}
      {canWrite && targets.length ? (
        <MoreFields label="Write a version">
          <ActionForm
            action={writeTranslation.bind(null, org, brand, adaptation.id, fields)}
            submitLabel="Save version"
            className="flex flex-col gap-3"
          >
            <Field id="translation-target" label="For">
              <Select id="translation-target" name="target" defaultValue={targets[0]?.value}>
                {targets.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </Select>
            </Field>
            <p className="text-[12px] text-fg-muted">
              Start from the original below. Keep brand words as written and every number the same. For a market, write each price in its currency.
            </p>
            {fields.map((f) => (
              <Field key={f} id={`copy_${f}`} label={fieldLabel(f)}>
                <Textarea id={`copy_${f}`} name={`copy_${f}`} rows={3} defaultValue={editable(adaptation.copy[f])} />
              </Field>
            ))}
          </ActionForm>
        </MoreFields>
      ) : null}
    </Card>
  );
}

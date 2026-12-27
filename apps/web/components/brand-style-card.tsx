import { ChipChoice, ChipInput, Disclosure, Field, PictureChoice, QuestionCard, Textarea } from "@mos/ui";
import Link from "next/link";

import type { Schemas } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { ChipLimit } from "@/components/chip-limit";
import { PromptBox } from "@/components/prompt-box";
import { Art } from "@/components/art";
import { MAX_TRAITS, TIERS, TRAITS } from "@/lib/brand-style";
import type { FormState } from "@/lib/form";

type Out = Schemas["BrandStyleOut"];

/**
 * The brand's style: where it sits, its personality, its look and what it never does, plus
 * the card every writer, the brand check and every picture or video prompt read (owner ask
 * 2026-12-21, "superb quality content"). The groups come from Customer groups.
 */
export function BrandStyleCard({
  out,
  audiencesHref,
  canWrite,
  action,
}: {
  out: Out;
  audiencesHref: string;
  canWrite: boolean;
  action: (prev: FormState, form: FormData) => Promise<FormState>;
}) {
  const style = out.style;
  const groups =
    out.core_groups + out.niche_groups === 0
      ? "No main or niche customer groups yet."
      : `${out.core_groups} main and ${out.niche_groups} niche customer ${out.core_groups + out.niche_groups === 1 ? "group" : "groups"}.`;
  return (
    <QuestionCard
      title="Your brand's style"
      hint="Where your brand sits and how it feels. Every post, platform version, picture and video your AI team makes follows it, and inspirations are remade in it."
      art={<Art name="paintbrush" size={72} />}
    >
      {canWrite ? (
        <ActionForm action={action} submitLabel="Save the style">
          <input type="hidden" name="expected_version" value={out.profile_version ?? 0} />
          <PictureChoice
            name="tier"
            legend="Where does your brand sit?"
            defaultValue={style?.tier ?? undefined}
            options={TIERS.map((t) => ({ value: t.value, label: t.label, hint: t.hint, icon: <Art name={t.art} size={56} /> }))}
          />
          <ChipLimit name="traits" max={MAX_TRAITS}>
            <ChipChoice
              name="traits"
              legend={`Its personality (up to ${MAX_TRAITS})`}
              defaultValue={style?.traits ?? []}
              options={TRAITS.map((t) => ({ value: t.value, label: t.label, emoji: t.emoji }))}
            />
          </ChipLimit>
          <Field id="style-words" label="In your own words" hint='One line, e.g. "Strong at every age: we make older members feel young again."'>
            <Textarea id="style-words" name="in_their_words" defaultValue={style?.in_their_words ?? ""} maxLength={600} className="min-h-20" />
          </Field>
          <PromptBox
            purpose="picture"
            id="style-look"
            name="picture_look"
            label="How pictures and videos should look"
            hint="Light, colours, places, people. e.g. real members, morning light, no posed stock smiles."
            defaultValue={style?.picture_look ?? ""}
            maxLength={600}
            rows={2}
          />
          <ChipInput name="never" legend="Never say or show" defaultValues={style?.never ?? []} addLabel="Add a never" maxLength={200} max={10} />
        </ActionForm>
      ) : style ? (
        <p className="text-sm text-fg-muted">{[TIERS.find((t) => t.value === style.tier)?.label, ...(style.traits ?? [])].filter(Boolean).join(", ")}</p>
      ) : (
        <p className="text-sm text-fg-muted">Not set yet.</p>
      )}
      <p className="text-[0.8125rem] text-fg-muted">
        {groups}{" "}
        <Link href={audiencesHref} className="font-medium text-accent hover:underline">
          Mark groups as main or niche
        </Link>{" "}
        and say how to speak to them, show them and make them feel.
      </p>
      {out.card ? (
        <Disclosure label="See what your AI team is told" openLabel="Hide what your AI team is told">
          <pre className="mt-3 whitespace-pre-wrap text-[0.8125rem] leading-relaxed text-fg">{out.card}</pre>
        </Disclosure>
      ) : null}
    </QuestionCard>
  );
}

import { DateInput, Disclosure, Field, Input, Textarea } from "@mos/ui";

interface ClaimDefaults {
  claim_text?: string;
  disclosure?: string | null;
  evidence?: string;
  markets?: string;
  no_evidence_acknowledged?: boolean;
  valid_from?: string | null;
  valid_to?: string | null;
}

export function ClaimFields({
  id,
  defaults = {},
}: {
  id: string;
  defaults?: ClaimDefaults;
}) {
  return (
    <>
      <Field
        id={`${id}-text`}
        label="Statement"
        hint="Exactly as it may appear in marketing."
      >
        <Textarea
          id={`${id}-text`}
          name="claim_text"
          required
          minLength={3}
          maxLength={2000}
          rows={2}
          defaultValue={defaults.claim_text}
        />
      </Field>
      <Field
        id={`${id}-disclosure`}
        label="Required small print (optional)"
        hint="Words that must appear wherever the statement is used, e.g. T&Cs apply. The checks stop content that leaves them out."
      >
        <Input
          id={`${id}-disclosure`}
          name="disclosure"
          maxLength={500}
          defaultValue={defaults.disclosure ?? undefined}
        />
      </Field>
      <Field
        id={`${id}-evidence`}
        label="Evidence"
        hint="One per line: a link, or kind: name — details, e.g. study: Traveller survey 2026 — 2,000 people. Kinds: document, study, certification, internal data, note."
      >
        <Textarea
          id={`${id}-evidence`}
          name="evidence"
          rows={3}
          defaultValue={defaults.evidence}
        />
      </Field>
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          name="no_evidence_acknowledged"
          defaultChecked={defaults.no_evidence_acknowledged}
          className="mt-1"
        />
        <span>
          There is no evidence for this statement, and approvers should know
          that.
        </span>
      </label>
      <Disclosure
        label="Where and when it applies"
        openLabel="Hide where and when it applies"
        keepMounted
      >
        <div className="mt-3 flex flex-col gap-4">
          <Field
            id={`${id}-markets`}
            label="Countries (optional)"
            hint="Two-letter country codes separated by commas, such as IN, AE. Empty means everywhere."
          >
            <Input
              id={`${id}-markets`}
              name="markets"
              defaultValue={defaults.markets}
            />
          </Field>
          <div className="grid grid-cols-1 gap-3 min-[400px]:grid-cols-2">
            <Field id={`${id}-from`} label="Valid from" hint="Leave empty for no limit.">
              <DateInput
                id={`${id}-from`}
                name="valid_from"
                defaultValue={defaults.valid_from ?? undefined}
              />
            </Field>
            <Field id={`${id}-to`} label="Valid to" hint="Leave empty for no limit.">
              <DateInput
                id={`${id}-to`}
                name="valid_to"
                defaultValue={defaults.valid_to ?? undefined}
              />
            </Field>
          </div>
        </div>
      </Disclosure>
    </>
  );
}

import { Field, Input, Textarea } from "@mos/ui";

interface ClaimDefaults {
  claim_text?: string;
  disclosure?: string | null;
  evidence?: string;
  markets?: string;
  no_evidence_acknowledged?: boolean;
  valid_from?: string | null;
  valid_to?: string | null;
}

export function ClaimFields({ id, defaults = {} }: { id: string; defaults?: ClaimDefaults }) {
  return (
    <>
      <Field id={`${id}-text`} label="Claim" hint="Exactly as it may appear in marketing.">
        <Textarea id={`${id}-text`} name="claim_text" required minLength={3} maxLength={2000} rows={2} defaultValue={defaults.claim_text} />
      </Field>
      <Field
        id={`${id}-disclosure`}
        label="Required disclosure (optional)"
        hint="Words that must appear wherever the claim is used, e.g. T&Cs apply. QA fails content that leaves them out."
      >
        <Input id={`${id}-disclosure`} name="disclosure" maxLength={500} defaultValue={defaults.disclosure ?? undefined} />
      </Field>
      <Field
        id={`${id}-evidence`}
        label="Evidence"
        hint="One per line: a link, or kind: reference — description (kinds: document, study, certification, internal_data, note)."
      >
        <Textarea id={`${id}-evidence`} name="evidence" rows={3} defaultValue={defaults.evidence} />
      </Field>
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" name="no_evidence_acknowledged" defaultChecked={defaults.no_evidence_acknowledged} className="mt-1" />
        <span>There is no evidence for this claim, and approvers should know that.</span>
      </label>
      <Field id={`${id}-markets`} label="Markets (optional)" hint="Country codes, comma separated, e.g. IN, AE. Empty means everywhere.">
        <Input id={`${id}-markets`} name="markets" defaultValue={defaults.markets} />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        <Field id={`${id}-from`} label="Valid from">
          <Input id={`${id}-from`} name="valid_from" type="date" defaultValue={defaults.valid_from ?? undefined} />
        </Field>
        <Field id={`${id}-to`} label="Valid to">
          <Input id={`${id}-to`} name="valid_to" type="date" defaultValue={defaults.valid_to ?? undefined} />
        </Field>
      </div>
    </>
  );
}

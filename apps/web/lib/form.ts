import { isProblem } from "@mos/api-client";

export interface FormState {
  ok?: string;
  error?: string;
  details?: string[];
}

const MESSAGES: Record<string, string> = {
  validation_failed: "Some fields are not valid.",
  unknown_kpi: "That KPI is not in the registry.",
  baseline_required: "Enter a baseline, or say why it is unavailable.",
  target_not_an_improvement: "The target must improve on the baseline in the KPI's direction.",
  floor_beyond_target: "The floor must sit between the baseline and the target.",
  currency_required: "Money KPIs need a currency.",
  weights_must_cover_active_objectives: "Weights must cover every active objective.",
  invalid_weights: "At least one objective needs a weight above zero.",
  forbidden: "Your role does not allow this.",
  already_decided: "Someone already decided this.",
  human_confirmation_required: "Only a person can confirm this.",
  invalid_fact_key: "Keys are lower_snake_case, for example founded_year.",
  unsupported_type: "That file type is not accepted. Use PDF, Word (.docx), HTML, Markdown or text.",
  file_too_large: "The file is larger than the upload limit.",
  upload_missing: "The file did not reach storage. Try again.",
  invalid_state: "This document has already moved on. Refresh the page.",
};

/** Turns an API problem into a message a person can act on. */
export function problemState(error: unknown, fallback = "That did not work. Try again."): FormState {
  if (!isProblem(error)) return { error: fallback };
  const details =
    error.code === "validation_failed" && Array.isArray(error.detail)
      ? (error.detail as { loc?: unknown[]; msg?: string }[]).map(
          (d) => `${(d.loc ?? []).filter((p) => p !== "body").join(".")}: ${d.msg ?? ""}`,
        )
      : undefined;
  return { error: MESSAGES[error.code] ?? error.title ?? fallback, details };
}

export const text = (form: FormData, key: string): string => String(form.get(key) ?? "").trim();
export const optional = (form: FormData, key: string): string | null => text(form, key) || null;
export const lines = (form: FormData, key: string): string[] =>
  text(form, key)
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
export const csv = (form: FormData, key: string): string[] =>
  text(form, key)
    .split(",")
    .map((l) => l.trim())
    .filter(Boolean);

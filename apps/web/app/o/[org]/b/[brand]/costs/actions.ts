"use server";

import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { formatMinor, toMinor } from "@/lib/money";

const NAME = { day: "Daily", month: "Monthly" } as const;

/** Lowering a limit applies at once; raising one asks for MFA step-up first. */
export async function setLimit(
  org: string,
  brand: string,
  period: "day" | "month",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const limit = toMinor(text(form, "limit"), "USD");
  if (limit === null || limit < 0) return { error: "Enter an amount in US dollars, for example 30.00." };
  const reason = text(form, "reason");
  if (reason.length < 3) return { error: "Say why the limit changes." };
  const path = `/o/${org}/b/${brand}/costs`;
  const client = await api(path);
  const result = await client.PUT("/api/v1/orgs/{org_id}/model-quotas/{period}", {
    params: { path: { org_id: org, period } },
    body: { limit_minor: limit, currency: "USD", reason },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(path);
  return { ok: `${NAME[period]} limit set to ${formatMinor(result.data.limit_minor, result.data.currency)}.` };
}

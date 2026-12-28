"use server";

import { createPublicApiClient } from "@mos/api-client";
import { revalidatePath } from "next/cache";

import { bookingProblem, isBookToken } from "@/lib/booking";
import { config } from "@/lib/config";
import { type FormState, text } from "@/lib/form";

/** Books the time the person picked. Their details go to the business that sent the link. */
export async function bookCall(token: string, _prev: FormState, form: FormData): Promise<FormState> {
  if (!isBookToken(token)) return { error: bookingProblem(undefined) };
  const startsAt = text(form, "starts_at");
  if (!startsAt) return { error: "Pick a time first." };
  const result = await createPublicApiClient(config().apiUrl).POST("/api/v1/book/{token}", {
    params: { path: { token } },
    body: {
      starts_at: startsAt,
      name: text(form, "name"),
      phone: text(form, "phone") || null,
      email: text(form, "email") || null,
      note: text(form, "note") || null,
    },
  });
  if (result.error) {
    const code = typeof result.error === "object" && result.error && "code" in result.error ? String(result.error.code) : undefined;
    return { error: bookingProblem(code) };
  }
  revalidatePath(`/book/${token}`);
  return { ok: "Your call is booked." };
}

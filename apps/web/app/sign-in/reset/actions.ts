"use server";

import { resetPassword, WorkOSUnavailable } from "@/lib/workos";

export interface ResetState {
  error?: string;
  done?: boolean;
}

/** Sets the new password from the emailed link (WorkOS checks the link's token). */
export async function choosePassword(_prev: ResetState, form: FormData): Promise<ResetState> {
  const token = String(form.get("token") ?? "").slice(0, 200);
  const password = String(form.get("password") ?? "");
  if (!token) return { error: "This link isn't complete. Ask for a new one from the sign-in page." };
  if (password.length < 10) return { error: "Use at least 10 characters for your password." };
  try {
    const result = await resetPassword(token, password.slice(0, 1000));
    if (result === "done") return { done: true };
    if (result === "weak") return { error: "Choose a stronger password: longer, and not a common one." };
    return { error: "This link has run out or was already used. Ask for a new one from the sign-in page." };
  } catch (error) {
    if (error instanceof WorkOSUnavailable) return { error: "We couldn't reach the sign-in service. Try again in a minute." };
    throw error;
  }
}

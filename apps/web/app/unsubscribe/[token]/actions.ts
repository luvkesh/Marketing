"use server";

import { redirect } from "next/navigation";

import type { FormState } from "@/lib/form";
import { unsubscribeByLink } from "@/lib/unsubscribe";

export async function confirmUnsubscribe(token: string, _prev: FormState, _form: FormData): Promise<FormState> {
  let done;
  try {
    done = await unsubscribeByLink(token, false);
  } catch {
    return { error: "We could not unsubscribe you just now. Try again in a few minutes." };
  }
  if (!done) return { error: "This unsubscribe link is not valid." };
  redirect(`/unsubscribe/${token}`);
}

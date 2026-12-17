"use server";

import { redirect } from "next/navigation";

import type { FormState } from "@/lib/form";
import { asLocale, DEFAULT_LOCALE, translator } from "@/lib/i18n";
import { unsubscribeByLink } from "@/lib/unsubscribe";

export async function confirmUnsubscribe(
  token: string,
  lang: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  // The bound locale came through the browser: only a supported one is used.
  const t = translator(asLocale(lang) ?? DEFAULT_LOCALE);
  let done;
  try {
    done = await unsubscribeByLink(token, false);
  } catch {
    return { error: t("unsubscribe.error.later") };
  }
  if (!done) return { error: t("unsubscribe.invalid.title") };
  redirect(`/unsubscribe/${token}`);
}

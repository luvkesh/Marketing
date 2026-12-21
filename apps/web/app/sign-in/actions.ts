"use server";

import { findCompanySignIn } from "@/lib/company-sign-in";
import { safeReturnTo } from "@/lib/session";

const EMAIL = /^[^\s@]{1,64}@[^\s@]+\.[^\s@]{2,}$/;

export interface CompanySignInState {
  error?: string;
  /** The address typed, shown again after an error (the form is reset after each try). */
  email?: string;
  /** Where the browser goes next: the sign-in route, which redirects to the provider. */
  go?: string;
}

/**
 * "Sign in with your company": finds the work email's company sign-in. The browser then
 * loads the sign-in route itself (a full page load, since it redirects to another site).
 */
export async function signInWithCompany(_prev: CompanySignInState, form: FormData): Promise<CompanySignInState> {
  const email = String(form.get("email") ?? "").trim();
  const returnTo = safeReturnTo(String(form.get("returnTo") ?? ""));
  if (email.length > 254 || !EMAIL.test(email)) return { email, error: "Enter your work email, like name@company.com." };
  let found;
  try {
    found = await findCompanySignIn(email);
  } catch {
    return { email, error: "We couldn't reach company sign-in just now. Try again in a minute, or continue with email." };
  }
  if (found.kind === "not_set_up") {
    return {
      email,
      error: "Your company hasn't set up single sign-on with AutoGrow X yet. Continue with email instead.",
    };
  }
  if (found.kind === "not_offered") return { email, error: "Company sign-in isn't switched on here yet. Continue with email." };
  if (found.kind === "busy") return { email, error: "Too many tries for this company just now. Wait a minute and try again." };
  const params = new URLSearchParams({ organization: found.organization, returnTo });
  return { go: `/auth/login?${params.toString()}` };
}

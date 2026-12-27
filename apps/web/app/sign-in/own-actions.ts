"use server";

import { MAX_ACCOUNTS } from "@/lib/accounts";
import { AccountsFull } from "@/lib/auth";
import { clearPending, keep, readPending, signedIn, visitor, writePending } from "@/lib/own-sign-in";
import {
  type Channel,
  type MethodChoice,
  type Method,
  SecondStepProblem,
  start,
  startFirstPhone,
  verify as verifySecondStep,
} from "@/lib/second-step";
import { safeReturnTo } from "@/lib/session";
import { cleanCode } from "@/lib/sign-in-code";
import {
  challengeApp,
  createAccount,
  enrolApp,
  finishTwoStep,
  type Outcome,
  sendCode,
  sendPasswordReset,
  signInWithCode,
  signInWithPassword,
  verifyEmail,
  WorkOSUnavailable,
} from "@/lib/workos";

/** Where the own sign-in screens are (components/own-sign-in.tsx). */
export type OwnStep =
  | "email"
  | "password"
  | "code"
  | "sign_up"
  | "verify"
  | "enrol"
  | "app_code"
  | "reset_sent"
  | "second_choose"
  | "second_code";

export interface OwnSignInState {
  step: OwnStep;
  email?: string;
  error?: string;
  /** Which field `error` is about, when a step has several (the sign-up's email). */
  errorOn?: "email";
  notice?: string;
  /** The authenticator app's QR code (a data: image from WorkOS) and its secret, to type in. */
  qr?: string;
  secret?: string;
  /** The app's own second step: the ways this person can get a code, and where it went. */
  methods?: MethodChoice[];
  channels?: Channel[];
  method?: Method;
  sentTo?: string | null;
  /** Where to write when no code channel is switched on (lib/site-pricing contactEmail). */
  contact?: string;
  /** Signed in: where the browser goes now. */
  go?: string;
}

const METHODS: readonly Method[] = ["app", "sms", "whatsapp"];
const CHANNELS: readonly Channel[] = ["sms", "whatsapp"];
const LATE = "That took too long. Please start again.";

const EMAIL = /^[^\s@]{1,64}@[^\s@]+\.[^\s@]{2,}$/;
const CODE = /^\d{6}$/;
const UNREACHABLE = "We couldn't reach the sign-in service. Try again in a minute.";

function field(form: FormData, name: string, max = 254): string {
  return String(form.get(name) ?? "").trim().slice(0, max);
}

function typedCode(form: FormData): string {
  return cleanCode(String(form.get("code") ?? ""));
}

/** Turns WorkOS's answer into the next screen: signed in, or the step still to do. */
async function next(outcome: Outcome, email: string, returnTo: string, add: boolean): Promise<OwnSignInState> {
  if (outcome.ok) return signedIn(outcome.session, email, returnTo, add);
  if ("error" in outcome) return { step: "password", email, error: outcome.error };
  const { pending } = outcome;
  const adding = add ? { add: true } : {};
  if (pending.kind === "verify_email") {
    await writePending({ pending, returnTo, ...adding });
    return { step: "verify", email: pending.email || email };
  }
  if (pending.kind === "enrol") {
    const app = await enrolApp(pending.userId);
    if (!app) return { step: "email", email, error: UNREACHABLE };
    await writePending({ pending, returnTo, challengeId: app.challengeId, ...adding });
    return { step: "enrol", email: pending.email || email, qr: app.qr, secret: app.secret };
  }
  const challengeId = await challengeApp(pending.factorId);
  if (!challengeId) return { step: "email", email, error: UNREACHABLE };
  await writePending({ pending, returnTo, challengeId, ...adding });
  return { step: "app_code", email: pending.email || email };
}

/** Every step of the own sign-in screens, told apart by the button's `intent`. */
export async function ownSignIn(prev: OwnSignInState, form: FormData): Promise<OwnSignInState> {
  const [intent = "", choice = ""] = field(form, "intent", 30).split(":");
  const returnTo = safeReturnTo(field(form, "returnTo", 500));
  // Shown and sent as it will be kept: without spaces, in small letters.
  const email = (field(form, "email") || prev.email || "").toLowerCase();
  // From "Add another account" (a hidden field on every step).
  const add = field(form, "add", 1) === "1";
  try {
    switch (intent) {
      case "back":
        await clearPending();
        return { step: "email", email };
      case "email":
        if (!EMAIL.test(email)) return { step: "email", email, error: "Enter your email, like name@company.com." };
        return { step: "password", email };
      case "password": {
        const password = String(form.get("password") ?? "");
        if (!password) return { step: "password", email, error: "Enter your password." };
        return next(await signInWithPassword(email, password.slice(0, 1000), await visitor()), email, returnTo, add);
      }
      case "send_code":
        if (!EMAIL.test(email)) return { step: "email", email, error: "Enter your email, like name@company.com." };
        if (!(await sendCode(email))) return { step: "password", email, error: UNREACHABLE };
        return { step: "code", email, notice: `We emailed a 6-digit code to ${email}.` };
      case "code": {
        const code = typedCode(form);
        if (!CODE.test(code)) return { step: "code", email, error: "Enter the 6 digits from the email." };
        const outcome = await signInWithCode(email, code, await visitor());
        if (!outcome.ok && "error" in outcome) return { step: "code", email, error: outcome.error };
        return next(outcome, email, returnTo, add);
      }
      case "sign_up_start":
        return { step: "sign_up", email };
      case "sign_up": {
        const password = String(form.get("password") ?? "");
        if (!EMAIL.test(email)) return { step: "sign_up", email, error: "Enter your email, like name@company.com.", errorOn: "email" };
        if (password.length < 10) return { step: "sign_up", email, error: "Use at least 10 characters for your password." };
        const made = await createAccount(email, password.slice(0, 1000));
        if (made === "weak") return { step: "sign_up", email, error: "Choose a stronger password: longer, and not a common one." };
        if (made === "failed") return { step: "sign_up", email, error: UNREACHABLE };
        if (made === "exists") {
          // Never say an address already has an account (a stranger could learn who uses
          // the app). Its owner, who typed the right password, is simply signed in; anyone
          // else sees the same "we emailed a code to check it's yours" step a new account
          // gets, and the code emailed is a sign-in code only the address's owner reads.
          const tried = await signInWithPassword(email, password.slice(0, 1000), await visitor());
          if (tried.ok || !("error" in tried)) return next(tried, email, returnTo, add);
          await clearPending();
          if (!(await sendCode(email))) return { step: "sign_up", email, error: UNREACHABLE };
          return { step: "verify", email };
        }
        return next(await signInWithPassword(email, password, await visitor()), email, returnTo, add);
      }
      case "verify_resend": {
        // WorkOS's email-check error gives no way to send its code again (read 2026-12-22:
        // workos.com/docs/reference/authkit/authentication-errors), so a sign-in code is
        // emailed instead (/magic-auth, as "Email me a code instead" does): using it proves
        // the address too.
        const pending = await readPending();
        const target = pending?.pending.kind === "verify_email" ? pending.pending.email || email : email;
        if (!EMAIL.test(target)) return { step: "email", email, error: LATE };
        if (!(await sendCode(target))) return { step: "verify", email: target, error: UNREACHABLE };
        await clearPending();
        return { step: "code", email: target, notice: `We emailed a new 6-digit code to ${target}.` };
      }
      case "verify": {
        const code = typedCode(form);
        const pending = await readPending();
        if (!CODE.test(code)) return { step: "verify", email, error: "Enter the 6 digits from the email." };
        if (pending?.pending.kind !== "verify_email") {
          // Sign-up for an address that already had an account: the code emailed was a
          // sign-in code (see "sign_up").
          if (!EMAIL.test(email)) return { step: "email", email, error: "That took too long. Please start again." };
          const outcome = await signInWithCode(email, code, await visitor());
          if (!outcome.ok && "error" in outcome) return { step: "verify", email, error: outcome.error };
          return next(outcome, email, returnTo, add);
        }
        const outcome = await verifyEmail(pending.pending.token, code, await visitor());
        if (!outcome.ok && "error" in outcome) return { step: "verify", email, error: outcome.error };
        return next(outcome, email, pending.returnTo, pending.add === true || add);
      }
      case "enrol_start": {
        const pending = await readPending();
        if (pending?.pending.kind !== "enrol") return { step: "email", email, error: "That took too long. Please start again." };
        return next({ ok: false, pending: pending.pending }, pending.pending.email || email, pending.returnTo, pending.add === true || add);
      }
      case "app_code": {
        const code = typedCode(form);
        const pending = await readPending();
        if (!pending?.challengeId || pending.pending.kind === "verify_email" || pending.pending.kind === "second_step") {
          return { step: "email", email, error: "That took too long. Please start again." };
        }
        const here = pending.pending.kind === "enrol" ? "enrol" : "app_code";
        if (!CODE.test(code)) return { step: here, email, qr: prev.qr, secret: prev.secret, error: "Enter the 6 digits from your authenticator app." };
        const outcome = await finishTwoStep(pending.pending.token, pending.challengeId, code, await visitor());
        if (!outcome.ok && "error" in outcome) {
          return { step: here, email, qr: prev.qr, secret: prev.secret, error: outcome.error };
        }
        return next(outcome, email, pending.returnTo, pending.add === true || add);
      }
      case "second_start": {
        const pending = await readPending();
        const method = choice as Method;
        if (pending?.pending.kind !== "second_step") return { step: "email", email, error: LATE };
        if (!METHODS.includes(method)) return { ...prev, step: "second_choose" };
        try {
          const started = await start(pending.pending.session.accessToken, method);
          await writePending({ ...pending, pending: { ...pending.pending, firstPhone: false }, challengeId: started.challengeId });
          return { ...prev, step: "second_code", error: undefined, method, sentTo: started.sentTo };
        } catch (error) {
          if (error instanceof SecondStepProblem) return { ...prev, step: "second_choose", error: error.message };
          throw error;
        }
      }
      case "phone_start": {
        const pending = await readPending();
        const channel = choice as Channel;
        const number = field(form, "number", 24);
        if (pending?.pending.kind !== "second_step") return { step: "email", email, error: LATE };
        if (!CHANNELS.includes(channel)) return { ...prev, step: "second_choose", error: "Pick text or WhatsApp." };
        try {
          const started = await startFirstPhone(pending.pending.session.accessToken, number, channel);
          await writePending({ ...pending, pending: { ...pending.pending, firstPhone: true }, challengeId: started.challengeId });
          return { ...prev, step: "second_code", error: undefined, method: channel, sentTo: started.sentTo };
        } catch (error) {
          if (error instanceof SecondStepProblem) return { ...prev, step: "second_choose", error: error.message };
          throw error;
        }
      }
      case "second_code": {
        const pending = await readPending();
        const code = typedCode(form);
        if (pending?.pending.kind !== "second_step" || !pending.challengeId) return { step: "email", email, error: LATE };
        if (!CODE.test(code)) return { ...prev, step: "second_code", error: "Enter the 6 digits." };
        const { session, firstPhone } = pending.pending;
        try {
          await verifySecondStep(session.accessToken, pending.challengeId, code, firstPhone === true);
        } catch (error) {
          if (error instanceof SecondStepProblem) return { ...prev, step: "second_code", error: error.message };
          throw error;
        }
        const go = await keep(session, pending.returnTo, pending.add === true || add);
        await clearPending();
        return { step: "email", go };
      }
      case "second_other":
        return { ...prev, step: "second_choose", error: undefined };
      case "forgot":
        if (!EMAIL.test(email)) return { step: "password", email, error: "Enter your email first." };
        await sendPasswordReset(email);
        return { step: "reset_sent", email };
      default:
        return { step: "email", email };
    }
  } catch (error) {
    if (error instanceof WorkOSUnavailable) return { ...prev, error: UNREACHABLE };
    // Five other accounts are signed in here: one has to sign out before another is added.
    if (error instanceof AccountsFull) return { step: "email", email, error: `${MAX_ACCOUNTS} accounts are signed in here already. Sign out of one, then add this one.` };
    throw error;
  }
}

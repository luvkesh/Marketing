"use server";

import { revalidatePath } from "next/cache";

import type { components } from "@mos/api-client";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import { ALREADY_SENT, STALE_PAGE, keyFor, replayed, sentProblem } from "@/lib/idempotency";
import { buttonLinkProblem, offerLinkProblem, weekPeriods } from "@/lib/listing";

type Body = components["schemas"]["ListingUpdateIn"];
type Change = Body["change"];

/** What the forms call the API's fields, for their error messages. */
const LABELS = {
  redeem_url: "Link to use the offer",
  coupon_code: "Coupon code",
  starts_on: "First day",
  ends_on: "Last day",
  url: "Button link",
};

const QUEUED = "Queued: it goes to Google as you once your controls allow it, and shows Live once Google confirms it.";

/** `pageKey` is made when the page was shown, so pressing again asks Google once. */
async function ask(org: string, brand: string, account: string, pageKey: string, change: Change): Promise<FormState> {
  const key = keyFor("listing", pageKey);
  if (!key) return STALE_PAGE;
  const root = `/o/${org}/b/${brand}/listing`;
  const client = await api(root);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/listing-updates", {
    params: { path: { org_id: org, brand_id: brand } },
    body: { integration_account_id: account, change, idempotency_key: key },
  });
  if (result.error) return sentProblem(result.error, (e) => problemState(e, undefined, LABELS));
  revalidatePath(root);
  return { ok: replayed(result) ? ALREADY_SENT : QUEUED };
}

export async function postOffer(
  org: string,
  brand: string,
  account: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const starts = text(form, "starts_on");
  const ends = text(form, "ends_on");
  if (!text(form, "title") || !text(form, "summary")) return { error: "Give the offer a title and say what it is." };
  if (!starts || !ends) return { error: "Say the offer's first and last day." };
  const link = text(form, "redeem_url");
  const linkProblem = offerLinkProblem(link);
  if (linkProblem) return { error: linkProblem };
  return ask(org, brand, account, pageKey, {
    kind: "offer",
    title: text(form, "title"),
    summary: text(form, "summary"),
    coupon_code: text(form, "coupon_code") || null,
    redeem_url: link || null,
    terms: text(form, "terms") || null,
    starts_on: starts,
    ends_on: ends,
  });
}

export async function postUpdate(
  org: string,
  brand: string,
  account: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const summary = text(form, "summary");
  if (!summary) return { error: "Write the update first." };
  const action = text(form, "button");
  const url = text(form, "button_url");
  if (action && action !== "CALL" && !url) return { error: "Add the link the button opens." };
  const linkProblem = action && action !== "CALL" ? buttonLinkProblem(url) : null;
  if (linkProblem) return { error: linkProblem };
  type Button = NonNullable<Extract<Change, { kind: "update" }>["button"]>;
  const button: Button | null = action
    ? { action: action as Button["action"], url: action === "CALL" ? null : url }
    : null;
  return ask(org, brand, account, pageKey, { kind: "update", summary, button });
}

export async function setHours(
  org: string,
  brand: string,
  account: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const week = weekPeriods((name) => text(form, name));
  if ("error" in week) return { error: week.error };
  return ask(org, brand, account, pageKey, { kind: "hours", periods: week.periods });
}

export async function setSpecialDay(
  org: string,
  brand: string,
  account: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const day = text(form, "day");
  if (!day) return { error: "Pick the day." };
  const closed = form.get("closed") === "on";
  const open = text(form, "open");
  const close = text(form, "close");
  if (!closed && (!open || !close)) return { error: "Say when you open and close that day, or tick Closed." };
  return ask(org, brand, account, pageKey, {
    kind: "special_hours",
    day,
    closed,
    open: closed ? null : open,
    close: closed ? null : close === "00:00" ? "24:00" : close,
    name: text(form, "name") || null,
  });
}

export async function addPhoto(
  org: string,
  brand: string,
  account: string,
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const version = text(form, "asset_version_id");
  if (!version) return { error: "Pick a picture from your Media library." };
  type Photo = Extract<Change, { kind: "photo" }>;
  return ask(org, brand, account, pageKey, {
    kind: "photo",
    asset_version_id: version,
    category: (text(form, "category") || "ADDITIONAL") as NonNullable<Photo["category"]>,
  });
}

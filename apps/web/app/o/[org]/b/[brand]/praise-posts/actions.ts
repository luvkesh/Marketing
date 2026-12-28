"use server";

import { isProblem } from "@mos/api-client";
import { revalidatePath } from "next/cache";

import { api } from "@/lib/api";
import { type FormState, problemState, text } from "@/lib/form";
import type { PraiseLook, PraiseQuote } from "@/lib/praise";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/praise-posts`;

const MESSAGES: Record<string, string> = {
  not_their_words: "Use the customer's own words, exactly as they wrote them. You can shorten them, but not change them.",
  excerpt_length: "Pick between 12 and 280 letters of the review.",
  not_good: "Only 4 and 5 star reviews can become praise posts.",
  already_made: "This review already has a quote.",
  withdrawn: "This customer took their permission back, so their words can't be used.",
  people_only: "Only a person can record a customer's yes.",
};

function problem(error: unknown): FormState {
  const state = problemState(error);
  if (!isProblem(error)) return state;
  if (error.code === "picture_letters") {
    const letters = Array.isArray(error.detail) ? (error.detail as { letters?: string }[]).map((d) => d.letters ?? "").join("") : "";
    return { ...state, error: `The picture draws English and Hindi letters and emoji. Pick words without ${letters || "these letters"}. The quote still shows on your wall.` };
  }
  const message = MESSAGES[error.code];
  return message ? { ...state, error: message } : state;
}

const LOOK_VALUES: PraiseLook[] = ["night", "paper", "sky", "leaf"];
const look = (form: FormData): PraiseLook => {
  const value = text(form, "style") as PraiseLook;
  return LOOK_VALUES.includes(value) ? value : "night";
};

/** Records the customer's yes and makes the quote. */
export async function allowQuote(org: string, brand: string, reviewId: string, _prev: FormState, form: FormData): Promise<FormState> {
  const nameStyle = text(form, "name_style") as PraiseQuote["name_style"];
  const how = text(form, "permission_how") as PraiseQuote["permission_how"];
  const note = text(form, "permission_note");
  if (note.length < 3) return { error: "Say how and when they said yes, so it can be shown later." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/praise", {
    params: { path: { org_id: org, brand_id: brand } },
    body: {
      review_id: reviewId,
      excerpt: text(form, "excerpt"),
      name_style: ["full", "first_initial", "anonymous"].includes(nameStyle) ? nameStyle : "first_initial",
      permission_how: ["review_reply", "message", "in_person", "other"].includes(how) ? how : "other",
      permission_note: note,
      on_wall: form.get("on_wall") === "on",
      style: look(form),
    },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Saved with their yes. Make the picture, or find it on your wall." };
}

/** Draws the quote as a square post picture in the media library. */
export async function makePicture(org: string, brand: string, quoteId: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/praise/{quote_id}/picture", {
    params: { path: { org_id: org, brand_id: brand, quote_id: quoteId } },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Picture made. It is in your media library, ready for any post." };
}

/** Changes the look, or puts the quote on or off the wall. */
export async function changeQuote(org: string, brand: string, quoteId: string, _prev: FormState, form: FormData): Promise<FormState> {
  const wall = text(form, "wall");
  const client = await api(root(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/praise/{quote_id}", {
    params: { path: { org_id: org, brand_id: brand, quote_id: quoteId } },
    body: wall ? { on_wall: wall === "on" } : { style: look(form) },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  return { ok: wall === "on" ? "On your wall." : wall === "off" ? "Off your wall." : "Look changed. Make the picture again to use it." };
}

/** The customer changed their mind: off the wall at once, no new pictures. */
export async function withdrawQuote(org: string, brand: string, quoteId: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/praise/{quote_id}/withdraw", {
    params: { path: { org_id: org, brand_id: brand, quote_id: quoteId } },
  });
  if (result.error) return problem(result.error);
  revalidatePath(root(org, brand));
  return { ok: "Taken off your wall. Take down any posts that used it, too." };
}

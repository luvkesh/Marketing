import type { Tone } from "@mos/ui";

/** Lead Hunter's stages in plain words, in the order a lead moves through them (rule lead-stage@1). */
export const STAGES = ["ready", "checking", "watching", "booked", "won", "lost"] as const;
export type Stage = (typeof STAGES)[number];

const STAGE: Readonly<Record<Stage, { label: string; tone: Tone; hint: string }>> = {
  ready: { label: "Ready to buy", tone: "success", hint: "They need it soon, the budget fits and you can reach them." },
  checking: { label: "Checking", tone: "info", hint: "They asked about buying. Find out what they need and when." },
  watching: { label: "Just watching", tone: "neutral", hint: "Curious so far, nothing about buying yet." },
  booked: { label: "Call booked", tone: "accent", hint: "A call or meeting is booked." },
  won: { label: "Won", tone: "success", hint: "They bought after they became a lead." },
  lost: { label: "Lost", tone: "danger", hint: "Not a fit, or they said no." },
};

export function stageInfo(stage: string): { label: string; tone: Tone; hint: string } {
  return STAGE[stage as Stage] ?? { label: stage, tone: "neutral", hint: "" };
}

export function isStage(value: string | undefined): value is Stage {
  return STAGES.includes(value as Stage);
}

export const TIMINGS = [
  { value: "unknown", label: "Not known yet" },
  { value: "now", label: "Now" },
  { value: "this_month", label: "This month" },
  { value: "later", label: "Later" },
] as const;

export const BUDGETS = [
  { value: "unknown", label: "Not known yet" },
  { value: "fits", label: "Fits what you sell" },
  { value: "too_low", label: "Too low" },
] as const;

/** Stages a person may pick. Call booked comes from a booked call; "auto" hands the stage back to the rule. */
export const PERSON_STAGES = [
  { value: "auto", label: "Let Lead Hunter decide" },
  { value: "watching", label: "Just watching" },
  { value: "checking", label: "Checking" },
  { value: "ready", label: "Ready to buy" },
  { value: "won", label: "Won" },
  { value: "lost", label: "Lost" },
] as const;

const CHANNEL: Readonly<Record<string, string>> = {
  whatsapp: "WhatsApp",
  instagram: "Instagram",
  instagram_dm: "Instagram message",
  facebook: "Facebook",
  messenger: "Messenger",
  youtube: "YouTube",
  email: "Email sign-up",
  team: "Added by your team",
  quiz_completed: "Quiz",
  ad_form: "Ad form",
  ad_chat: "Chat from an ad",
  linkedin: "LinkedIn",
  x: "X",
  threads: "Threads",
};

/** Where the lead first showed up, such as "WhatsApp" or "Instagram". */
export function channelLabel(channel: string): string {
  return CHANNEL[channel] ?? channel.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

/** The rule's reason without its rule name: "asked about buying; still to find out what they need". */
export function reasonText(reason: string): string {
  const text = reason.replace(/^[a-z-]+@\d+:\s*/, "");
  return text ? text.charAt(0).toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".") : "";
}

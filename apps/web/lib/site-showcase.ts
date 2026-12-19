/**
 * The landing page's showcase copy: the AI team, the wider set of tools, the old way against
 * the new, and how to start. The same honesty rule as lib/site.ts applies: every line names
 * something the app does today. No customer counts, ratings, prices or results. Counts shown
 * on the page are worked out from this file and the app's own menu, never typed in.
 */
import { NAV } from "@/lib/nav";
import type { Art } from "@/lib/site";

/** Accounts a business can connect; each has a connector under apps/api/src/mos/connectors. */
export const CHANNELS = [
  "Instagram",
  "Facebook",
  "Google Search",
  "Google Analytics",
  "Google Ads",
  "Meta Ads",
  "WhatsApp",
  "Email",
  "Your website",
] as const;

export type Specialist = { role: string; does: string; icon: string };

/**
 * The AI team. Each entry is an active agent definition in the API
 * (apps/api/src/mos/agents/definitions); a draft agent is not listed.
 */
export const TEAM: Specialist[] = [
  { role: "Strategist", does: "Turns your goals into a plan for the month.", icon: "target" },
  { role: "Market researcher", does: "Studies your market, rivals and customers.", icon: "binoculars" },
  { role: "Search analyst", does: "Finds what people search for before they buy.", icon: "search" },
  { role: "Ideas scout", does: "Spots what is worth talking about next.", icon: "lightbulb" },
  { role: "Copywriter", does: "Writes pages, emails and ads in your voice.", icon: "notebook-pen" },
  { role: "Social writer", does: "Shapes each piece for every channel.", icon: "smartphone" },
  { role: "Brand guardian", does: "Checks every word against your rules.", icon: "shield-check" },
  { role: "SEO strategist", does: "Lines up the fixes your website needs.", icon: "globe" },
  { role: "Community manager", does: "Sorts every comment and drafts your reply.", icon: "messages-square" },
  { role: "Data analyst", does: "Explains your numbers in plain words.", icon: "chart-column" },
  { role: "Assistant", does: "Answers anything. Takes jobs from you in chat.", icon: "bot" },
];

/** What each of the five feature panels includes, as a short ticked list. */
export const FEATURE_POINTS: Record<Art, string[]> = {
  plan: ["Research on your market and rivals", "Festivals and seasons planned early", "A full calendar, month after month"],
  create: ["Posts, emails, web pages and ads", "Checked against your brand rules", "Only statements you approved"],
  publish: ["Social, website, email and WhatsApp", "Sent on schedule, without you", "Confirmed live by each platform"],
  ads: ["Budget limits that hold", "Every change written down", "Spend and sales side by side"],
  results: ["Numbers from your own accounts", "The source on every figure", "Summaries saved for you each week"],
};

export type Power = { title: string; body: string; icon: string; wide?: boolean };

/** More of the app, beyond the five panels. Every entry is a working page in the app's menu. */
export const POWERS: Power[] = [
  {
    title: "Competitor watch",
    body: "See what your rivals charge, post and advertise. Know the day something changes.",
    icon: "binoculars",
    wide: true,
  },
  { title: "Reviews", body: "Google, Google Play and App Store reviews in one place.", icon: "star" },
  { title: "Festivals & seasons", body: "Every big date, and when to start so nothing is rushed.", icon: "party-popper" },
  { title: "Trends", body: "Catch rising searches and turn them into pages.", icon: "flame" },
  { title: "Page tests", body: "Two versions of a page. See which one wins.", icon: "flask-conical" },
  {
    title: "Money",
    body: "What you spent, what you sold, and what each rupee of marketing brought back. Counted from your own orders.",
    icon: "coins",
    wide: true,
  },
  { title: "Leads", body: "The people most likely to buy, ranked for you.", icon: "magnet" },
  { title: "One inbox", body: "Post comments and WhatsApp messages, together.", icon: "inbox" },
  { title: "What customers say", body: "The themes in your comments, messages and reviews.", icon: "message-quote" },
  { title: "Creators", body: "Find creators who fit your brand.", icon: "clapperboard" },
  { title: "Scheduled tasks", body: "Routine work that repeats itself.", icon: "alarm-clock" },
  { title: "Ask", body: "Ask anything in chat, or hand over a job.", icon: "sparkles" },
];

export type Versus = { before: string; after: string };

/** Marketing without the app, and with it. */
export const VERSUS: Versus[] = [
  { before: "An agency, a freelancer and a pile of tools", after: "One app that does the work" },
  { before: "Posting when you find the time", after: "A full calendar, running every day" },
  { before: "Ad spend you check too late", after: "Limits enforced before money moves" },
  { before: "A different report from every platform", after: "One set of numbers, each with its source" },
  { before: "Work that stops when people do", after: "A team that works day and night" },
];

export type Step = { title: string; body: string; icon: string };

/** Guided setup, as the app's setup wizard runs it. */
export const STEPS: Step[] = [
  { title: "Tell it about your business", body: "Paste your website. It reads your brand from it.", icon: "building" },
  { title: "Set your goals and budget", body: "More sales, more enquiries, more visits. You pick.", icon: "target" },
  { title: "Choose how much it does alone", body: "Suggest, ask first, or act on its own.", icon: "rocket" },
];

export type Stat = { value: string; label: string };

/** Counts taken from the product itself, so the page cannot drift from the app. */
export function stats(): Stat[] {
  const tools = Math.floor(NAV.length / 10) * 10;
  return [
    { value: String(TEAM.length), label: "AI specialists on your team" },
    { value: `${tools}+`, label: "tools in one app" },
    { value: "24/7", label: "always working" },
    { value: "1", label: "tap pauses everything" },
  ];
}

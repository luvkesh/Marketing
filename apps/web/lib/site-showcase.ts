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

/**
 * `icon` names a picture in the 3D set; `hero` names the specialist's own 3D character in
 * public/art/heroes (drawn in Figma, 2026-12-20: each agent a green and gold AI superhero doing
 * its one job).
 */
export type Specialist = { role: string; does: string; icon: string; hero: string };

/**
 * The AI team. Each entry is an active agent definition in the API
 * (apps/api/src/mos/agents/definitions); a draft agent is not listed.
 */
export const TEAM: Specialist[] = [
  { role: "Strategist", does: "Turns your goals into a plan for the month.", icon: "target", hero: "strategist" },
  { role: "Market researcher", does: "Studies your market, rivals and customers.", icon: "binoculars", hero: "researcher" },
  { role: "Search analyst", does: "Finds what people search for before they buy.", icon: "search", hero: "search" },
  { role: "Ideas scout", does: "Spots what is worth talking about next.", icon: "lightbulb", hero: "ideas" },
  { role: "Copywriter", does: "Writes pages, emails and ads in your voice.", icon: "notebook-pen", hero: "copywriter" },
  { role: "Social writer", does: "Shapes each piece for every channel.", icon: "smartphone", hero: "social" },
  { role: "Brand guardian", does: "Checks every word against your rules.", icon: "shield-check", hero: "brand" },
  { role: "SEO strategist", does: "Lines up the fixes your website needs.", icon: "globe", hero: "seo" },
  { role: "Community manager", does: "Sorts every comment and drafts your reply.", icon: "messages-square", hero: "community" },
  { role: "Data analyst", does: "Explains your numbers in plain words.", icon: "chart-column", hero: "data" },
  { role: "Assistant", does: "Answers anything. Takes jobs from you in chat.", icon: "bot", hero: "assistant" },
];

/** `icon` names a picture in the app's 3D set (public/art/icons). */
export type Detail = { title: string; body: string; icon: string };
/** `lead` is the big line, one entry per line on a wide screen. */
export type Chapter = { lead: string[]; details: Detail[] };

/**
 * The five feature chapters: a headline for each, and three things worth knowing in detail.
 * The chapter's own title and first line stay in lib/site.ts (FEATURES), where the audio tour
 * reads them.
 */
export const CHAPTERS: Record<Art, Chapter> = {
  plan: {
    lead: ["One goal in.", "A whole month out."],
    details: [
      {
        title: "It does the homework",
        icon: "binoculars",
        body: "Your market, your rivals and what people are searching for, studied before a single post is planned.",
      },
      {
        title: "It knows the calendar",
        icon: "calendar",
        body: "Festivals, seasons and sale dates are spotted early, each with a start date, so nothing is ever rushed.",
      },
      {
        title: "Every post earns its place",
        icon: "target",
        body: "Nothing is posted to fill a gap. Each item on the calendar says which of your goals it serves.",
      },
    ],
  },
  create: {
    lead: ["Your voice.", "On everything."],
    details: [
      {
        title: "It learns how you sound",
        icon: "palette",
        body: "Give it your website and your guidelines. It picks up your tone, your words, and the things you never say.",
      },
      {
        title: "One idea, every format",
        icon: "images",
        body: "A single piece becomes a post, an email, a web page and a WhatsApp message, each shaped for its place.",
      },
      {
        title: "Checked before you see it",
        icon: "shield-check",
        body: "Every draft is tested against your brand rules, and makes only the statements you approved.",
      },
    ],
  },
  publish: {
    lead: ["You press nothing.", "It is already out."],
    details: [
      {
        title: "Everywhere your customers are",
        icon: "globe",
        body: "Social media, your website, email and WhatsApp, from one calendar instead of five logins.",
      },
      {
        title: "On the dot",
        icon: "alarm-clock",
        body: "Scheduled for the day and the hour, and sent without a reminder, a late night or a missed week.",
      },
      {
        title: "Live means proven live",
        icon: "badge-check",
        body: "It waits for each platform to confirm. Until then it says waiting, never done.",
      },
    ],
  },
  ads: {
    lead: ["Every rupee", "on a leash."],
    details: [
      {
        title: "A limit that holds",
        icon: "wallet",
        body: "You set the ceiling. It is checked in code before any money moves, so no clever idea can spend past it.",
      },
      {
        title: "Money follows what works",
        icon: "banknote-arrow-up",
        body: "It watches what each ad brings back and proposes where the money would work harder, inside your limit.",
      },
      {
        title: "Nothing happens in the dark",
        icon: "scroll-text",
        body: "Every budget change is written down: what changed, when, and why. Read it any time.",
      },
    ],
  },
  results: {
    lead: ["Numbers", "with receipts."],
    details: [
      {
        title: "Straight from the source",
        icon: "plug",
        body: "Results are read from your own accounts and your own orders, not from a platform grading its own work.",
      },
      {
        title: "Tap any number",
        icon: "search",
        body: "See where it came from and how it was worked out. If you can't check it, it isn't shown as fact.",
      },
      {
        title: "Missing is never zero",
        icon: "clipboard-list",
        body: "When a number can't be known, it says so, tells you why, and tells you how to fix it.",
      },
    ],
  },
};

/** The line that lights up word by word above the chapters. */
export const SAYING = ["It plans.", "It writes.", "It publishes.", "It advertises.", "It measures.", "You stay the boss."];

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
  { title: "One inbox", body: "Comments, WhatsApp messages and reviews, in one queue.", icon: "inbox" },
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

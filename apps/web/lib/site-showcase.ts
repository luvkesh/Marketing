/**
 * The landing page's showcase copy: the AI team, the wider set of tools, the old way against
 * the new, and how to start. The same honesty rule as lib/site.ts applies: every line names
 * something the app does today. No customer counts, ratings or results; prices only in lib/site-pricing.ts, from the approved list. Counts shown
 * on the page are worked out from this file and the app's own menu, never typed in.
 */
import { NAV } from "@/lib/nav";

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

/** Under the team: what the whole system promises (owner's words, 2026-12-20). */
export const TEAM_POINTS = ["Always working.", "Fully autonomous, within your rules.", "One tap pauses everything."];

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

/** Marketing without the app, and with it (owner's words, 2026-12-20). */
export const VERSUS: Versus[] = [
  { before: "Multiple agencies and freelancers.", after: "One connected AI team." },
  { before: "Endless tools and logins.", after: "One place for everything." },
  { before: "Constant follow-ups.", after: "Work that runs around the clock." },
  { before: "Missed opportunities.", after: "Opportunities spotted automatically." },
  { before: "Marketing that stops when people stop working.", after: "You always stay in control." },
];

/**
 * `shot` is a picture of the app's own screen for that step (public/landing/setup), taken
 * from the setup wizard and AI permissions page; `alt` says what it shows.
 */
export type Step = { title: string; body: string; shot: string; alt: string };

/** Guided setup, as the app runs it (owner's words, 2026-12-20). */
export const STEPS: Step[] = [
  {
    title: "Tell us about your business.",
    body: "Connect your website. Super Grow OS learns about your brand.",
    shot: "/landing/setup/1-reading.webp",
    alt: "The app reading a website: found your website, looking for your pages, picking out your name, colours, logo and products, filling in your answers.",
  },
  {
    title: "Set your goals and budgets.",
    body: "More sales. More enquiries. More traffic. You decide.",
    shot: "/landing/setup/2-goals.webp",
    alt: "Goals suggested from the website, such as more sales, more enquiries and getting better known.",
  },
  {
    title: "Switch on your AI team.",
    body: "Choose your level of autonomy. Your marketing team gets to work.",
    shot: "/landing/setup/3-autonomy.webp",
    alt: "The AI permissions page: how much the AI may do alone for planning, social posts, paid ads and reporting.",
  },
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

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
];

/**
 * Chief MO, the assistant you talk to (agent d0.assistant), who hands the work to the team
 * (owner, 2026-12-30: "You, Chief MO, AI Team"). The owner wants Chief MO drawn as a full 3D
 * character like the rest of the team ("like a AI Model, similar to these guys"); the owner
 * picked a woman (gold bob, emerald blazer dress, gold tablet) to match the narrator, drawn in the Chief MO thread (PR 696), same file.
 * The home page takes her picture only from `hero` (heroes/<hero>.webp), so the woman's
 * redraw (owner, 2026-12-30) is one file swap.
 */
export const CHIEF = {
  role: "Chief MO",
  does: "Your chief marketing officer. Takes your asks in chat and runs the team.",
  hero: "chief-mo",
} as const;

/**
 * How many AI agents are switched on in the product: every active agent definition in
 * apps/api/src/mos/agents/definitions, Chief MO included. test/site-showcase.test.ts counts
 * them and fails when this differs. The page pictures the best known of them (TEAM).
 */
export const AGENT_COUNT = 22;

/**
 * The rest of the active agents, which have no character drawn yet: named on the page so the
 * count adds up (owner, 2026-12-30: "why 11 when as per last message it was 22?!"). `id` is
 * the agent definition; `soon` marks one that waits for a channel that is not live yet.
 */
export const MORE_AGENTS: { id: string; name: string; soon?: string }[] = [
  { id: "cmo.strategist", name: "Strategy writer" },
  { id: "cmo.monthly_planner", name: "Month planner" },
  { id: "d2.business_profiler", name: "Setup helper" },
  { id: "d2.brand_profiler", name: "Brand reader" },
  { id: "d2.trend_scout", name: "Trend scout" },
  { id: "d4.translator", name: "Translator" },
  { id: "d4.video_director", name: "Video director" },
  { id: "d4.clip_finder", name: "Clip finder" },
  { id: "d4.note_editor", name: "Note editor" },
  { id: "d5.content_critic", name: "Content critic" },
  { id: "d9.sales_assistant", name: "Sales assistant", soon: "on WhatsApp, soon" },
];

/**
 * One day with the team, morning to night (owner, 2026-12-30: "Primarily Missions Control with
 * some parts taken from One Day"). Each card is one moment: the time, who does it (a TEAM role
 * or Chief MO, by its picture) and one line. Every line is something the app does today; the
 * test checks the roles and that the times run in order. `sky` picks the card's colour.
 */
export type DayMoment = { time: string; who: string; hero: string; line: string; sky: "dawn" | "morning" | "noon" | "day" | "evening" | "night" };
export const DAY: DayMoment[] = [
  { time: "07:00", who: "Ideas scout", hero: "ideas", line: "Spots what people are talking about today.", sky: "dawn" },
  { time: "09:00", who: "Copywriter", hero: "copywriter", line: "Turns it into posts, in your voice.", sky: "morning" },
  { time: "11:00", who: CHIEF.role, hero: CHIEF.hero, line: "Sends you the posts. You tap yes.", sky: "noon" },
  { time: "13:00", who: "Social writer", hero: "social", line: "Shapes each one for every channel, out on time.", sky: "day" },
  { time: "18:00", who: "Data analyst", hero: "data", line: "Reads what worked, from your real accounts.", sky: "evening" },
  { time: "23:00", who: "Strategist", hero: "strategist", line: "Plans tomorrow while you sleep.", sky: "night" },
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

/**
 * `was` names the line icon beside the old way (components/landing-showcase.tsx), `icon` the
 * 3D picture beside the new way (public/art/icons). Each line has its own (owner, 2026-12-20:
 * "icons are same. use distinct icons").
 */
export type Versus = {
  before: string;
  after: string;
  was: "people" | "logins" | "chasing" | "missed" | "stopped";
  icon: string;
};

/** Marketing without the app, and with it (owner's words, 2026-12-20). */
export const VERSUS: Versus[] = [
  { before: "Multiple agencies and freelancers.", after: "One connected AI team.", was: "people", icon: "ai-team" },
  { before: "Endless tools and logins.", after: "One place for everything.", was: "logins", icon: "inbox" },
  { before: "Constant follow-ups.", after: "Work that runs around the clock.", was: "chasing", icon: "alarm-clock" },
  { before: "Missed opportunities.", after: "Opportunities spotted automatically.", was: "missed", icon: "binoculars" },
  {
    before: "Marketing that stops when people stop working.",
    after: "You always stay in control.",
    was: "stopped",
    icon: "key",
  },
];

export type Outcome = { title: string; sub: string; icon: string };

/** "So, what do you get?" as the landing film ends (2026-12-20). */
export const OUTCOMES: Outcome[] = [
  { title: "A whole month, planned.", sub: "Posts for every week, on your calendar.", icon: "calendar" },
  { title: "Every post, checked before it goes out.", sub: "Against your own rules.", icon: "shield-check" },
  { title: "A quiet Home that says: all clear.", sub: "Nothing waiting for you.", icon: "house" },
];

export type Stat = { value: string; label: string };

/** Counts taken from the product itself, so the page cannot drift from the app. */
export function stats(): Stat[] {
  const tools = Math.floor(NAV.length / 10) * 10;
  return [
    { value: String(AGENT_COUNT), label: "AI agents on your team" },
    { value: `${tools}+`, label: "tools in one app" },
    { value: "24/7", label: "always working" },
    { value: "1", label: "tap pauses everything" },
  ];
}

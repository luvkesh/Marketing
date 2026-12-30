/**
 * Brand-level navigation. A module appears here only once its page and backend both work
 * (CLAUDE.md constraint 13); later modules are added by the PR that ships them.
 *
 * Plain words for business owners as much as marketers (owner, 2026-12-17): labels use
 * everyday words, and each page keeps the words people may know it by in `aliases`, so
 * the search still finds "Integrations" or "Autonomy". Pages sit in a few groups that
 * open as needed (progressive disclosure); Home, Approvals, Ask (the chat assistant) and the
 * Academy (video course, owner 2026-12-20: "a new section: Academy") stay at the top.
 */

import { DAILY_NAME } from "./daily";

/** Menu picture names; the sidebar maps them to 3D pictures (lib/art.ts NAV_ART). */
export type NavIcon =
  | "home"
  | "daily"
  | "approvals"
  | "ask"
  | "academy"
  | "plan"
  | "create"
  | "reach"
  | "results"
  | "business"
  | "controls"
  | "settings";

export type NavGroupId = "plan" | "create" | "reach" | "results" | "business" | "controls" | "settings";

export interface NavGroup {
  id: NavGroupId;
  label: string;
  icon: NavIcon;
}

export interface NavItem {
  segment: string;
  label: string;
  /** The group it sits in; undefined for the pages always shown at the top. */
  group?: NavGroupId;
  /** Shown for top-level pages (groups carry the icon otherwise). */
  icon?: NavIcon;
  /** Other words for the page: its earlier name, the platforms' terms. Search matches them. */
  aliases?: readonly string[];
  /** The permission the page needs (`mos.iam.permissions`); undefined means every member. */
  permission?: string;
  /** Set per organization: the plan that includes this page when theirs leaves it out. */
  needsPlan?: string;
}

export const NAV_GROUPS: readonly NavGroup[] = [
  { id: "plan", label: "Plan", icon: "plan" },
  { id: "create", label: "Create", icon: "create" },
  { id: "reach", label: "Reach customers", icon: "reach" },
  { id: "results", label: "Results & money", icon: "results" },
  { id: "business", label: "Your business", icon: "business" },
  { id: "controls", label: "AI controls", icon: "controls" },
  { id: "settings", label: "Settings", icon: "settings" },
];

export const NAV: readonly NavItem[] = [
  { segment: "home", label: "Home", icon: "home", aliases: ["dashboard", "overview"] },
  {
    segment: "daily",
    // lib/daily.ts DAILY_NAME: the paper's name lives there alone.
    label: DAILY_NAME,
    icon: "daily",
    aliases: ["morning page", "newspaper", "today", "daily summary", "yesterday", "brief"],
  },
  { segment: "approvals", label: "Approvals", icon: "approvals", aliases: ["waiting", "review", "decide"] },
  // lib/assistant.ts ASSISTANT_NAME: the assistant's name (owner, 2026-12-29).
  { segment: "ask", label: "Chief Mo", icon: "ask", aliases: ["ask", "cmo", "assistant", "chat", "help", "conversations"] },
  {
    segment: "academy",
    label: "Academy",
    icon: "academy",
    aliases: ["course", "learn", "lessons", "videos", "tutorials", "training", "explainers"],
  },

  {
    segment: "how-it-works",
    label: "How it works",
    group: "plan",
    aliases: ["bird's eye view", "flow", "getting started", "channels", "what is live"],
  },
  { segment: "objectives", label: "Goals", group: "plan", aliases: ["objectives", "targets", "kpi weights"] },
  { segment: "opportunities", label: "Ideas", group: "plan", aliases: ["opportunities", "topics"] },
  { segment: "strategy", label: "Strategy", group: "plan", aliases: ["positioning", "pillars"] },
  { segment: "campaigns", label: "Campaigns", group: "plan" },
  { segment: "calendar", label: "Calendar", group: "plan", aliases: ["schedule", "monthly plan"] },
  {
    segment: "competitors",
    label: "Competitors",
    group: "plan",
    aliases: ["competitor watch", "competitor list", "rivals", "prices", "ad library"],
  },
  {
    segment: "schedules",
    label: "Scheduled tasks",
    group: "plan",
    aliases: ["automation", "recurring", "routine", "repeat", "cron", "every week"],
  },
  { segment: "festivals", label: "Festivals & seasons", group: "plan", aliases: ["holidays", "festival planner", "travel seasons", "sales dates"] },

  { segment: "studio", label: "Studio", group: "create", aliases: ["content", "briefs", "posts", "write"] },
  {
    segment: "videos",
    label: "Video maker",
    group: "create",
    aliases: ["video", "reels", "shorts", "make a video", "presenter", "model", "human video"],
  },
  {
    segment: "clips",
    label: "Clip Mine",
    group: "create",
    aliases: ["long video", "podcast clips", "webinar clips", "cut clips", "repurpose video", "highlights"],
  },
  { segment: "trends", label: "Trends", group: "create", aliases: ["trending searches", "rising searches"] },
  {
    segment: "radar",
    label: "Spark Radar",
    group: "create",
    aliases: ["viral radar", "viral videos", "trending videos", "hooks", "opening lines", "what is taking off"],
  },
  { segment: "assets", label: "Media library", group: "create", aliases: ["assets", "images", "videos", "files"] },
  {
    segment: "fan-photos",
    label: "Fan photos",
    group: "create",
    aliases: ["ugc", "user generated content", "customer photos", "tagged posts", "reposts", "photo permission"],
  },
  { segment: "research", label: "Research", group: "create", aliases: ["findings", "market", "competitor research"] },
  { segment: "knowledge", label: "Knowledge", group: "create", aliases: ["documents", "facts"] },

  { segment: "website", label: "Website", group: "reach", aliases: ["seo", "pages", "site"] },
  {
    segment: "tracked-links",
    label: "Links & bio page",
    group: "reach",
    aliases: ["short link", "tracked link", "link in bio", "bio link", "instagram bio", "utm", "clicks"],
  },
  {
    segment: "quizzes",
    label: "Quizzes",
    group: "reach",
    aliases: ["quiz hook", "quiz", "lead quiz", "which suits you", "personality quiz", "lead magnet"],
  },
  {
    segment: "giveaways",
    label: "Lucky Draw",
    group: "reach",
    aliases: ["giveaway", "contest", "prize draw", "pick a winner", "comment to win"],
  },
  { segment: "ai-search", label: "AI search", group: "reach", aliases: ["chatgpt", "gemini", "perplexity", "ai answers", "geo"] },
  { segment: "page-tests", label: "Page tests", group: "reach", aliases: ["a/b test", "landing page test", "split test"] },
  {
    segment: "inbox",
    label: "Inbox",
    group: "reach",
    aliases: ["one inbox", "unified inbox", "queue", "everything waiting", "replies to send"],
  },
  {
    segment: "community",
    label: "Comments & messages",
    group: "reach",
    aliases: ["community", "replies", "social"],
  },
  {
    segment: "conversations",
    label: "Community threads",
    group: "reach",
    aliases: ["threads", "reddit", "discord", "forums"],
  },
  { segment: "reviews", label: "Reviews", group: "reach", aliases: ["reputation", "ratings", "google reviews", "app reviews", "play store"] },
  {
    segment: "review-magnet",
    label: "Review Magnet",
    group: "reach",
    aliases: ["ask for reviews", "get more reviews", "review requests", "google review link"],
  },
  {
    segment: "praise-posts",
    label: "Praise Posts",
    group: "reach",
    aliases: ["testimonials", "wall of love", "review pictures", "share reviews", "customer quotes"],
  },
  {
    segment: "listing",
    label: "Google listing",
    group: "reach",
    aliases: ["google business profile", "gbp", "google my business", "google maps", "opening hours", "offers", "business listing"],
  },
  {
    segment: "map-grid",
    label: "Map Grid",
    group: "reach",
    aliases: ["google maps rank", "maps ranking", "local rank", "geo grid", "near me", "local pack", "rank tracker"],
  },
  { segment: "email", label: "Email", group: "reach", aliases: ["newsletter", "campaign email"] },
  { segment: "whatsapp", label: "WhatsApp", group: "reach", aliases: ["broadcast", "templates"] },
  { segment: "creators", label: "Creators", group: "reach", aliases: ["influencers", "influencer finder", "collaborations"] },
  {
    segment: "team-sharing",
    label: "Team Megaphone",
    group: "reach",
    aliases: ["team sharing", "employee advocacy", "staff sharing", "share posts", "advocates", "share from my account"],
  },
  { segment: "ads", label: "Ads", group: "reach", aliases: ["google ads", "meta ads", "paid"] },
  { segment: "contacts", label: "Contacts", group: "reach", aliases: ["customers", "consent", "subscribers"], permission: "contacts.read" },
  { segment: "leads", label: "Lead Hunter", group: "reach", aliases: ["leads", "lead scoring", "hot leads", "likely buyers", "ready to buy", "qualify leads"], permission: "contacts.read" },

  { segment: "analytics", label: "Results", group: "results", aliases: ["analytics", "kpi", "reports", "numbers"] },
  {
    segment: "reports",
    label: "Saved reports",
    group: "results",
    aliases: ["results summary", "weekly report", "monthly report", "summaries"],
  },
  { segment: "sales", label: "Sales", group: "results", aliases: ["orders", "revenue", "attribution"] },
  {
    segment: "money",
    label: "Money",
    group: "results",
    aliases: ["roas", "mer", "cac", "return on ad spend", "ad spend", "profit", "commercial", "contribution"],
  },
  {
    segment: "payment-links",
    label: "Payment links",
    group: "results",
    aliases: ["upi", "qr code", "payment qr", "pay link", "collect payment", "upi link"],
  },
  {
    segment: "voice",
    label: "What customers say",
    group: "results",
    aliases: ["voice of customer", "feedback", "customer themes", "what people say"],
  },
  { segment: "budgets", label: "Budgets", group: "results", aliases: ["spend limits"] },
  { segment: "costs", label: "Costs", group: "results", aliases: ["ai costs", "spend"] },

  { segment: "company", label: "Company profile", group: "business", aliases: ["about", "brand profile"] },
  { segment: "catalog", label: "Products", group: "business", aliases: ["catalog"] },
  {
    segment: "languages",
    // Short enough for the menu's width ("Languages and markets" was cut to "Languages and mark…").
    label: "Languages & markets",
    group: "business",
    aliases: ["languages and markets", "markets", "translations", "regional languages", "currencies", "where you sell", "local"],
  },
  { segment: "audiences", label: "Customer groups", group: "business", aliases: ["audiences", "segments", "personas"] },
  { segment: "guidelines", label: "Brand guidelines", group: "business", aliases: ["tone", "voice", "style"] },
  { segment: "claims", label: "Approved statements", group: "business", aliases: ["claims", "approved claims"] },

  { segment: "autonomy", label: "AI permissions", group: "controls", aliases: ["autonomy", "levels", "what ai can do"] },
  { segment: "pauses", label: "Pause", group: "controls", aliases: ["pause switches", "stop", "emergency stop"] },
  { segment: "policies", label: "Rules", group: "controls", aliases: ["policy rules", "policies", "limits"] },
  { segment: "workflows", label: "Review steps", group: "controls", aliases: ["workflows", "approval steps", "runs"] },
  { segment: "workforce", label: "AI team", group: "controls", aliases: ["ai workforce", "agents"] },

  { segment: "integrations", label: "Connected accounts", group: "settings", aliases: ["integrations", "connect", "google", "meta"] },
  { segment: "team", label: "Team", group: "settings", aliases: ["members", "invite", "people"] },
  { segment: "alerts", label: "Alerts", group: "settings", aliases: ["notifications", "phone app", "mobile app", "install the app"] },
  {
    segment: "preferences",
    label: "Preferences",
    group: "settings",
    aliases: ["theme", "dark mode", "light mode", "appearance", "language", "hindi", "currency"],
  },
  { segment: "plan", label: "Plan & usage", group: "settings", aliases: ["plan", "limits", "seats", "billing", "usage"] },
  { segment: "export", label: "Export & delete", group: "settings", permission: "org.export", aliases: ["download", "delete organization"] },
  {
    segment: "audit",
    label: "Activity history",
    group: "settings",
    permission: "audit.read",
    aliases: ["audit log", "audit", "history"],
  },
];

/** The pages this member may open: an item with a `permission` shows only to those who hold it. */
export function visibleNav(rights: ReadonlySet<string>): NavItem[] {
  return NAV.filter((item) => !item.permission || rights.has(item.permission));
}

/** The group a page sits in, by its first path segment under the brand. */
export function groupOf(segment: string | undefined): NavGroupId | undefined {
  return NAV.find((item) => item.segment === segment)?.group;
}

/** The brand page segment of a path such as `/o/1/b/2/research/questions`. */
export function segmentOf(pathname: string, base: string): string | undefined {
  if (!pathname.startsWith(`${base}/`)) return undefined;
  return pathname.slice(base.length + 1).split("/")[0] || undefined;
}

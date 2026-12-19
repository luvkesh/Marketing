/**
 * The voice guide (owner, 2026-12-18): a spoken explanation of the page the person is on,
 * switched on or off from the top bar and kept on while they move around the app.
 *
 * It speaks only the fixed guide text below, never the person's data, and uses the
 * browser's own speech (Web Speech API `speechSynthesis`, preferring voices that run on
 * the device), so nothing is sent to a server of ours and nothing is paid for. The on/off
 * choice is a preferences cookie like the menu's (lib/nav-state.ts; no localStorage).
 *
 * Plain words for business owners (owner, 2026-12-17): say what the page is for and what to
 * do first, in two or three short sentences.
 */
import { cookieValue } from "./nav-state";

const KEY = "mos.voice.guide";
const EVENT = "mos-voice-guide";
const MAX_AGE = 60 * 60 * 24 * 365;

/** What the guide says on each brand page, by the page's first path segment. */
export const VOICE_GUIDE: Readonly<Record<string, string>> = {
  home: "This is Home. It shows what needs you today, how your marketing is doing, and what the AI team did lately. Start with anything marked as waiting for you.",
  approvals:
    "This is Approvals. Anything the AI team wants to publish, send or spend waits here until a person says yes. Open an item, read it, then approve or reject it.",
  ask: "This is Ask. Type a question or an instruction in plain words, such as show me last week's results. The assistant shows what it will do, and nothing happens until you press Confirm.",
  setup:
    "This is guided setup. Answer a few questions about your business, your goals and your accounts, one step at a time. You can skip a step and come back to it later.",

  objectives:
    "This is Goals. Say what you want marketing to achieve, such as more bookings or more visitors, and how much each goal matters. The AI team plans its work around these goals.",
  opportunities:
    "This is Ideas. The AI team suggests topics and chances to reach more customers, with the reason for each. Keep the ideas you like, and reject the rest.",
  strategy:
    "This is Strategy. It sets out who you are speaking to, what makes you different, and the main themes you talk about. Review it, and change anything that does not sound like your business.",
  campaigns:
    "This is Campaigns. A campaign groups the posts, emails and ads for one push, such as a holiday sale. Open one to see its plan, its content and how it is doing.",
  calendar:
    "This is the Calendar. It shows what is planned to go out, and when. Switch between month, week and list views, and open an item to see or change it.",
  festivals:
    "This is Festivals and seasons. It lists holidays and busy seasons for your business, so the AI team can plan posts and offers ahead. Add or edit dates that matter to you.",
  "page-tests":
    "This is Page tests. Try two versions of a web page and see which one gets more people to act. Start a test, then wait until the result says it is clear.",
  reviews:
    "This is Reviews. Customer reviews from your listings and app stores come here. Read them, and approve the replies the AI team drafts before they are posted.",
  creators:
    "This is Creators. Find people who make content your customers follow, and keep notes on the ones you might work with. Paid posts must carry a clear ad label.",
  leads:
    "This is Leads. It scores the people who showed interest, so you can see who is most likely to buy. You can send them to your sales system after you confirm.",
  voice:
    "This is What customers say. It groups what customers write in comments and reviews into topics, such as complaints or praise. Add your own topics to watch.",
  alerts:
    "This is Alerts. Choose what you want to hear about on your phone, such as items waiting for approval. Add the app to your Home Screen to get alerts.",
  competitors:
    "This is Competitors. Watch what other businesses in your market post, advertise and charge. Add a competitor to start following them.",
  schedules:
    "This is Scheduled tasks. Set work to repeat on its own, such as a results summary every Monday. You can pause or remove a task at any time.",

  studio:
    "This is the Studio, where content is made. Start from a brief, let the AI team write the post or article, then check it before it goes for approval.",
  trends:
    "This is Trends. It shows searches that are rising in your market right now. Use them to choose timely topics for posts and pages.",
  assets:
    "This is the Media library. Keep your images, videos and files here, so the AI team can use them in content. Upload a file to add it.",
  research:
    "This is Research. The AI team collects findings about your market and customers, each with its source. Read a finding, and keep or archive it.",
  knowledge:
    "This is Knowledge. Upload documents and facts about your business, so the AI team writes from what is true. Search them at any time.",

  website:
    "This is Website. See how your site's pages are doing in search, and review changes the AI team suggests before anything goes live.",
  community:
    "This is Comments and messages. Comments and messages from your social accounts arrive here, with suggested replies. Check a reply before it is sent.",
  conversations:
    "This is Community threads. It finds public discussions in forums and communities where your business could help. Nothing is posted without your approval.",
  email: "This is Email. Write and send email campaigns to people who agreed to hear from you, and see who opened and clicked.",
  whatsapp:
    "This is WhatsApp. Manage your message templates, broadcasts and chats with customers. WhatsApp must approve a template before it can be sent.",
  ads: "This is Ads. See your Google and Meta ads, what they cost and what they brought in. Changes to ads or budgets ask for approval first.",
  contacts:
    "This is Contacts. It lists your customers and subscribers, and what each one agreed to receive. Only people who agreed are ever messaged.",

  analytics:
    "This is Results. It shows how your marketing is doing, measured from your connected accounts. A number that cannot be measured says so, instead of showing zero.",
  reports:
    "This is Saved reports. Summaries of your results, made by hand or on a schedule, are kept here. Open one to read it.",
  sales:
    "This is Sales. It shows the orders, revenue and leads that came from your marketing, and which channel brought them.",
  money:
    "This is Money. It compares what you spend on marketing with what it brings back, so you can see what pays for itself.",
  budgets:
    "This is Budgets. Set how much may be spent, on what, and for how long. The AI team can never spend more than these limits.",
  costs: "This is Costs. It shows what the AI team has cost to run so far, and what it is likely to cost this month.",

  company:
    "This is Company profile. Describe your business in your own words, so the AI team knows who you are. Keep it up to date.",
  catalog:
    "This is Products. List what you sell and where you sell it. The AI team uses this list to write about the right things.",
  audiences:
    "This is Customer groups. Describe the kinds of customers you serve, and what each group cares about. Content is written for these groups.",
  guidelines:
    "This is Brand guidelines. Set how your business should sound, and words to use or avoid. Every piece of content is checked against them.",
  claims:
    "This is Approved statements. List the facts and promises the AI team may say about you. Anything else is held back for a person to check.",

  autonomy:
    "This is AI permissions. Choose what the AI team may do on its own, and what must wait for a person. Changes here ask you to sign in again.",
  pauses:
    "This is Pause. Stop all AI activity, or one channel, at once. Use it if anything looks wrong. You can resume when ready.",
  policies:
    "This is Rules. Set the things the AI team must always or never do. Every action is checked against these rules before it happens.",
  workflows:
    "This is Review steps. It shows who checks each piece of work before it goes out. The person who made something can never be its final reviewer.",
  workforce:
    "This is the AI team. See each AI helper, what it does, and how well it has performed. Open one to see its recent work.",

  integrations:
    "This is Connected accounts. Connect your Google, Meta and other accounts, so the AI team can read results and publish for you. You can disconnect at any time.",
  team: "This is Team. Invite the people you work with, and choose what each one can do.",
  preferences:
    "This is Preferences. Choose light, dark or auto for how the app looks, and the language of the menu. Owners and admins also set the currency new budgets and ads start in.",
  plan: "This is Plan and usage. See your plan's limits and how much of each you have used this month.",
  export:
    "This is Export and delete. Download a copy of all your data, or delete your organization. Only owners can use this page.",
  audit:
    "This is Activity history. Every change, by a person or the AI team, is recorded here with who did it and when.",
};

/** Said where a page has no guide of its own yet. */
export const FALLBACK_GUIDE =
  "Use the menu on the left to move between pages, or press Ask at the top to get help in plain words.";

/** The guide text for a path such as `/o/1/b/2/studio/briefs/9`, by its first segment under `base`. */
export function guideFor(pathname: string, base: string): string {
  if (!pathname.startsWith(`${base}/`)) return FALLBACK_GUIDE;
  const segment = pathname.slice(base.length + 1).split("/")[0] ?? "";
  return VOICE_GUIDE[segment] ?? FALLBACK_GUIDE;
}

/** The voice to speak with, by language: one on the device first, then any that fits, else the browser's default. */
export function pickVoice<V extends { lang: string; localService: boolean; default: boolean }>(
  voices: readonly V[],
  lang: string,
): V | undefined {
  const language = lang.toLowerCase().split(/[-_]/)[0] ?? "";
  const exact = (v: V) => v.lang.toLowerCase().replace("_", "-") === lang.toLowerCase();
  const sameLanguage = (v: V) => v.lang.toLowerCase().split(/[-_]/)[0] === language;
  return (
    voices.find((v) => v.localService && exact(v)) ??
    voices.find((v) => v.localService && sameLanguage(v)) ??
    voices.find(exact) ??
    voices.find(sameLanguage) ??
    voices.find((v) => v.default)
  );
}

export function subscribe(onChange: () => void): () => void {
  window.addEventListener(EVENT, onChange);
  return () => window.removeEventListener(EVENT, onChange);
}

/** "1" when the guide is on; a stable string, as `useSyncExternalStore` needs. */
export const voiceSnapshot = (): string => cookieValue(document.cookie, KEY);
export const serverSnapshot = (): string => "";

export function setVoiceGuide(on: boolean): void {
  const secure = window.location.protocol === "https:" ? "; Secure" : "";
  document.cookie = on
    ? `${KEY}=1; Path=/; Max-Age=${MAX_AGE}; SameSite=Lax${secure}`
    : `${KEY}=; Path=/; Max-Age=0; SameSite=Lax${secure}`;
  window.dispatchEvent(new Event(EVENT));
}

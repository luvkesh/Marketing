/**
 * The voice guide (owner, 2026-12-18): a spoken explanation of the page the person is on,
 * switched on or off from the top bar and kept on while they move around the app.
 *
 * It speaks only the fixed guide text below, never the person's data. Each text is a
 * recording in public/voice-guide/<segment>.mp3 in the site's warm voice (owner, 2026-12-20:
 * the browser's own speech was "a very bad computeristic voice"), the same voice as the
 * landing page. public/voice-guide/words.json holds the words each file was recorded from,
 * and test/voice-guide.test.ts fails when a text changes without a new recording. The on/off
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
  home:
    "This is Home. See what needs you today, how your marketing is doing, and what your AI team did lately. Start with anything marked waiting for you.",
  daily:
    "This is The Daily Grow, your business on one page each morning. Start with today's first thing, approve what waits, then see how yesterday went: numbers, sales, posts, trends and today's plan.",
  approvals:
    "This is Approvals. Anything your AI team wants to publish, send or spend waits here for your yes. Open a request, read it, then approve or reject it.",
  ask:
    "This is Chief Mo, your CMO. Say anything in your own words, such as, show me last week's results, or make a post for Friday. You see what will happen first, and nothing happens until you press Confirm.",
  setup:
    "This is guided setup. A few short questions about your business, your goals and your accounts. Skip any step and come back to it later.",
  objectives:
    "This is Goals. Say what you want from marketing, such as more bookings or more visitors, and which goal matters most. Your AI team plans everything around them.",
  opportunities:
    "This is Ideas. Topics worth posting about, ranked by how well they fit your goals. Keep the ones you like and reject the rest.",
  strategy:
    "This is Strategy. Your plan for the coming months: what you will do, why, and the themes you talk about. Someone other than the writer approves it.",
  campaigns:
    "This is Campaigns. A campaign gathers everything for one push, such as a holiday sale. Open one to see its goals, its dates and how it is doing.",
  calendar:
    "This is the Calendar. See what goes out, where and when. Switch between month, week and list, and open any entry to change it.",
  festivals:
    "This is Festivals and seasons. The holidays, seasons and sales worth planning around, and when to start. Add the dates that matter to your business.",
  "ai-search":
    "This is AI search. See if ChatGPT, Gemini, Perplexity, Claude and DeepSeek name your business when customers ask, and what to fix so they do. Each answer is a sample.",
  "map-grid":
    "This is Map Grid. See where your business comes on Google Maps, street by street around your shop, for the words customers search. Each square is an estimate from Google's own search.",
  "page-tests":
    "This is Page tests. Try a new version of a page against the one you have, and see which brings more enquiries or bookings.",
  academy:
    "This is the Academy. A short video course in digital marketing, one channel at a time, and videos on using AutoGrow X. Pick a lesson, choose your language, and mark it finished when you are done.",
  "how-it-works":
    "This is How it works. Every channel runs the same eight steps, from connecting an account to seeing results. Green means it works with your real account, blue a practice account, orange a step you do yourself. Tap a channel to see its journey.",
  listing:
    "This is Google listing. Post offers, set your opening hours and add photos on your Google Business Profile. It also tells you what needs attention next.",
  reviews:
    "This is Reviews. What customers say about you on Google and the app stores, and your replies, in one place.",
  "review-magnet":
    "This is Review Magnet. After every order, each customer is asked for a Google review with a one-tap link, the same way for everyone, only where they agreed to hear from you.",
  "praise-posts":
    "This is Praise Posts. Once a happy customer says yes, their own words become a ready post picture and a quote on your wall of love.",
  creators:
    "This is Creators. Find creators who fit your brand, see how engaged their followers are, and write to them yourself.",
  "team-sharing":
    "This is Team Megaphone. Your team can share your approved posts from their own accounts, if they choose to. Each person gets their own link, so you can see who brought in clicks.",
  leads:
    "This is Lead Hunter. It finds the people who may buy among those already talking to you, sorts them from just watching to ready to buy, and lets you check each one.",
  voice:
    "This is What customers say. Comments, messages and reviews, counted by themes you choose, such as praise or complaints. Add your own themes to watch.",
  alerts:
    "This is Alerts. Everything that needs you, such as work waiting for your OK. Add the app to your phone's home screen to get alerts there.",
  competitors:
    "This is Competitors. See what your competitors charge, post and advertise, and what changed. Add one to start watching.",
  schedules:
    "This is Scheduled tasks. Routine work that runs itself, such as a results summary every Monday. Pause or remove a task any time.",
  studio:
    "This is the Studio, where content is made. Start with a brief, then the main version, then a version for each channel. Nobody approves their own work.",
  videos:
    "This is the Video maker. Plan a short video with a strong hook in the first seconds, a calm pace and one idea, then get it cut for Shorts, Reels and posts.",
  clips:
    "This is Clip Mine. Upload one long video, such as a talk, a podcast or a webinar, and get about ten short clips, each with an opening line and captions. Use only videos your business has the right to use.",
  trends:
    "This is Trends. Searches that are rising on your site right now, and the pages made from them. Use them to pick timely topics.",
  radar:
    "This is Spark Radar. See which videos took off far above their usual views in your field, what was different about them, and save the opening lines to build your next seven videos on.",
  "fan-photos":
    "This is Fan photos. Customers' own posts about you. Ask the person who posted one, and share it only once they say yes. If they change their mind, it stops at once.",
  assets:
    "This is the Media library. Your pictures, videos, logos and templates, ready for your content. Upload a file to add it.",
  research:
    "This is Research. What you know about your market, competitors and customers, each finding with its source. Keep what is useful and archive the rest.",
  knowledge:
    "This is Knowledge. Upload your own documents and facts, so your AI team writes only from what is true. Search them any time.",
  website:
    "This is Website. See how your pages are doing, and review every change before it goes live. Checkout, account and legal pages are never touched.",
  inbox:
    "This is Inbox. Comments, WhatsApp messages, reviews and community threads that wait for you, in one queue, most urgent first. Reply or set them aside right here.",
  community:
    "This is Comments and messages. Comments on your posts and messages to your WhatsApp number, in one place. Replies are written and sent by people.",
  conversations:
    "This is Community threads. Public discussions in forums and communities where your brand could help. A reply always says it comes from you.",
  email:
    "This is Email. Send approved emails to people who agreed to hear from you. Every email carries its own unsubscribe link.",
  whatsapp:
    "This is WhatsApp. Your templates, broadcasts and chats. Meta must approve a template before it can be sent.",
  ads:
    "This is Ads. Your Google and Meta ads, what they cost and what they brought in. No change can pass your rules or your budgets.",
  contacts:
    "This is Contacts. The people you may email or message, and what each one agreed to. Nobody is contacted without their agreement.",
  analytics:
    "This is Results. How your numbers moved, measured from your connected accounts. A number that can't be measured says so, instead of showing zero.",
  reports:
    "This is Saved reports. Summaries of your results, saved by your scheduled tasks. Open one to read it.",
  sales:
    "This is Sales. Orders and leads from your own shop or booking system, each counted once.",
  money:
    "This is Money. What you spent, what you sold, and what each rupee of marketing brought back.",
  "payment-links":
    "This is Payment links. Make a UPI link and QR code for each offer, post or poster, and see which one brought in money. Customers pay you directly.",
  "tracked-links":
    "This is Links and bio page. Make a link to your website for each post, message or printed poster, and see how many clicks each one got. Put your best links on one page for your Instagram bio.",
  quizzes:
    "This is Quizzes. A short quiz, such as which trip suits you, gives each person a result and asks for their email or number. Offers go only to people who tick a box.",
  giveaways:
    "This is Lucky Draw. Run a giveaway on one of your posts. People enter free by commenting, the rules are checked for you, and the winner is picked in a way anyone can check.",
  budgets:
    "This is Budgets. Set how much may be spent, on what, and for how long. Your AI team can never spend past these limits.",
  costs:
    "This is Costs. What the AI cost you, by team, AI team member and task.",
  company:
    "This is Company profile. Who you are and how you sell, in your own words. Your AI team reads this before it plans or writes. Keep it current.",
  languages:
    "This is Languages and markets. The languages you write in, and the places you sell with their currency. Approved posts get a version for each, checked so no price or name changes by accident.",
  catalog:
    "This is Products. What you sell, with prices and costs. Your AI team uses this list to write about the right things.",
  audiences:
    "This is Customer groups. The kinds of people you serve, and what each group cares about. Your content is written for them.",
  guidelines:
    "This is Brand guidelines. How your business should sound, and the words to use or avoid. Everything written is checked against them.",
  claims:
    "This is Approved statements. The only facts and promises your content may state. Anything else is held back for a person to check.",
  autonomy:
    "This is AI permissions. Choose what your AI team may do alone, and what must wait for a person. Changes here ask you to confirm it's you.",
  pauses:
    "This is Pause. Stop everything, or just one channel, in one tap. Use it the moment anything looks wrong, and resume when you're ready.",
  policies:
    "This is Rules. What must always, or never, happen. Every action is checked against your rules before it goes out.",
  workflows:
    "This is Review steps. Work that happens in several steps: who does each one, in what order, and where it stands.",
  workforce:
    "This is your AI team. Meet each AI helper, see what it does and what it did lately. They read and suggest; your controls decide what goes out.",
  integrations:
    "This is Connected accounts. Connect Google, Meta and your other accounts on their own sign-in pages. We never ask for your passwords, and you can disconnect any time.",
  team:
    "This is Team. Invite the people you work with, and choose what each one may do.",
  preferences:
    "This is Preferences. Choose light, dark or auto, and the language of the menu. Owners and admins also set the currency new budgets and ads start in.",
  plan:
    "This is Plan and usage. What your plan allows, and how much of it you use now.",
  export:
    "This is Export and delete. Download a copy of everything, or delete your organization. Only owners can use this page.",
  audit:
    "This is Activity history. Every change, by a person or by the AI, with who made it and when. Nothing here can be edited or removed.",
};

/** Said where a page has no guide of its own yet. */
export const FALLBACK_GUIDE =
  "Use the menu to move between pages, or press Chief Mo at the bottom right and say what you need in your own words.";

/** The guide's key for a path such as `/o/1/b/2/studio/briefs/9`: its first segment under `base`, or "fallback". */
export function guideKeyFor(pathname: string, base: string): string {
  if (!pathname.startsWith(`${base}/`)) return "fallback";
  const segment = pathname.slice(base.length + 1).split("/")[0] ?? "";
  return segment in VOICE_GUIDE ? segment : "fallback";
}

/** The guide text for a path, by its first segment under `base`. */
export function guideFor(pathname: string, base: string): string {
  const key = guideKeyFor(pathname, base);
  return key === "fallback" ? FALLBACK_GUIDE : (VOICE_GUIDE[key] ?? FALLBACK_GUIDE);
}

/** The recording of a guide, by its key. */
export function guideAudio(key: string): string {
  return `/voice-guide/${key}.mp3`;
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

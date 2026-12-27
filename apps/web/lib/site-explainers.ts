/**
 * What each landing page example shows, moment by moment (owner, 2026-12-27: interactions
 * "should be kind of optional"). components/landing-explainer.tsx plays these beside the
 * example, and each demo in components/landing-demos.tsx moves to the same moment
 * (`useBeat`), so the order and count here must match the demo's own script.
 *
 * The same honesty rule as lib/site.ts: each sentence describes what the example shows and
 * what the app does today, with the example business's made-up content.
 */
import type { Beat } from "@/components/landing-explainer";

export type ExplainerId =
  | "setup"
  | "control"
  | "create"
  | "daily"
  | "publish"
  | "results"
  | "plan"
  | "ads"
  | "markets";

export const EXPLAIN: Record<ExplainerId, readonly Beat[]> = {
  setup: [
    { say: "You give it your website and your Instagram page.", ms: 3500 },
    {
      say: "It reads them and fills in your name, what you sell, who buys and how you sound. You just fix what's off.",
      ms: 7500,
    },
    { say: "It suggests goals from what your site shows. Keep the ones you like.", ms: 4500 },
    { say: "You connect your accounts on each platform's own sign-in page. It never sees a password.", ms: 5500 },
  ],
  control: [
    { say: "Suggest: it drafts the post and shows it to you. Publishing stays with you.", ms: 4500 },
    { say: "Ask first: it gets the post ready, then waits for your yes.", ms: 4000 },
    { say: "Act alone: routine work runs by itself, on schedule. Replies to customers always stay with a person.", ms: 6500 },
    { say: "One tap pauses everything at once. Nothing goes out until you switch it back on.", ms: 5000 },
  ],
  create: [
    { say: "You tell it what's new in one line: monsoon trips to Kerala are open.", ms: 4500 },
    { say: "It writes the post in your voice, shaped for each channel. Here, a premium email.", ms: 5000 },
    { say: "Every version is checked against your brand, your approved statements and the channel's length.", ms: 6000 },
  ],
  daily: [
    { say: "Home shows what's waiting: the post exactly as it will go out, already checked.", ms: 5000 },
    { say: "One click approves it. Home says: all clear.", ms: 3500 },
    { say: "Another day suits better? Drag it there. It keeps its time.", ms: 4000 },
  ],
  publish: [
    { say: "At its time, the post goes out to every channel you picked.", ms: 5500 },
    { say: "It only counts as live once each platform confirms it.", ms: 3500 },
  ],
  results: [
    { say: "Website visits, read straight from your Google Analytics. Nothing added, nothing rounded up.", ms: 6000 },
    { say: "Cost per enquiry, worked out in front of you: what you spent, divided by the enquiries you got.", ms: 6000 },
    { say: "Sales from email aren't connected yet, so it says Not available. Never a made-up zero.", ms: 5500 },
  ],
  plan: [
    { say: "A travel agency that wants more sales gets a month of offers, seasons and stories.", ms: 5000 },
    { say: "A hotel that wants more enquiries gets a different month, built for that goal.", ms: 5000 },
    { say: "Every planned day has its post, its picture and the reason it's there.", ms: 5000 },
  ],
  ads: [
    { say: "You set a monthly limit. Spending builds up toward it as the month goes.", ms: 4800 },
    { say: "At the limit, the ads pause. Not one rupee over.", ms: 3500 },
    { say: "Ask for more, and it's refused before anything is spent.", ms: 4000 },
  ],
  markets: [
    { say: "One approved post becomes a Marathi version for Pune, with its price in rupees.", ms: 5000 },
    { say: "A Tamil version for Chennai and Coimbatore. The ads reach just those places.", ms: 5000 },
    {
      say: "In Dubai, a rupee price left in by mistake is caught. It can't be approved until every check passes.",
      ms: 6500,
    },
  ],
};

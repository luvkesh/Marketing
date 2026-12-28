/**
 * Plain names for the numbers in the KPI registry (owner, 2026-12-17: "Even terms used on
 * Google, Meta and other platforms should be simplified"). The registry's own name stays
 * the platform's term, shown with `Term` beside the plain one, and in the "How it was
 * worked out" panel. A key without an entry here is shown by its registry name.
 */
import { glossaryEntry, GLOSSARY } from "./glossary";

export interface KpiWords {
  /** What the app calls the number. */
  plain: string;
  /** One sentence for someone new to marketing. */
  explanation: string;
}

/**
 * Numbers worked out from the brand's own orders and ad spend on the Money page, never from
 * readings, so Results cannot check them (the API's `reports.overview.MONEY_KPIS`; a test
 * compares the two lists). Sales are not among them: Results reads them from the daily
 * readings of the orders.
 */
export const MONEY_PAGE_KPIS: ReadonlySet<string> = new Set([
  "ad_spend",
  "ai_cost",
  "cac",
  "contribution_after_ad_spend",
  "first_party_roas",
  "mer",
]);

/**
 * Numbers built on sales credited to ads: the registry gives them `requires_context`
 * (attribution model and window), so Results sends how sales are credited with them (a test
 * compares this list with the registry).
 */
export const CREDITED_KPIS: ReadonlySet<string> = new Set([
  "first_party_attributed_revenue",
  "first_party_roas",
  "marketing_roi",
  "roas",
]);

/**
 * The context the API wants with a credited number, worded as the Money page words it
 * (`attribution_window` "30 days before each order"). Other numbers get none.
 */
export function creditingContext(kpi: string, model: string, days: number): Record<string, string> {
  if (!CREDITED_KPIS.has(kpi)) return {};
  return { attribution_model: model, attribution_window: `${days} days before each order` };
}

export const KPI_WORDS: Record<string, KpiWords> = {
  avg_search_position: {
    plain: "Place in Google, whole site",
    explanation: "Where your pages appear in Google's unpaid results on average; 1 is the top.",
  },
  branded_search_impressions: {
    plain: "Times shown in searches for your name",
    explanation: "How often your site appeared when people searched for your brand by name.",
  },
  cac: { plain: "Cost to win a customer", explanation: "All marketing spend divided by the number of new customers it brought." },
  churn_rate: { plain: "Customers lost", explanation: "The share of customers who stopped buying in the period." },
  contribution_margin: {
    plain: "Profit after direct costs",
    explanation: "Revenue minus the costs of making each sale, before fixed costs such as rent.",
  },
  conversion_rate: {
    plain: "Visits that became results",
    explanation: "Of every 100 visits or clicks, how many ended in a booking, sign-up or other result.",
  },
  cost_per_approved_asset: {
    plain: "Cost per approved piece of content",
    explanation: "What the AI work cost for each post, image or page a person approved.",
  },
  cpa: { plain: "Cost per result", explanation: "What you paid on average for each booking, sign-up or other result." },
  cpc: { plain: "Cost per click", explanation: "What you paid on average each time someone clicked your ad." },
  cpl: { plain: "Cost per lead", explanation: "What you paid on average for each enquiry from a possible customer." },
  cpm: { plain: "Cost per 1,000 views", explanation: "What you paid for your ad to be shown 1,000 times." },
  cpql: { plain: "Cost per good lead", explanation: "What you paid on average for each enquiry your team judged worth following up." },
  csat: { plain: "Customer satisfaction", explanation: "How happy customers say they are, from your own surveys." },
  calls_booked: { plain: "Calls booked", explanation: "Calls leads booked with you that are still on." },
  ctr: { plain: "Click rate", explanation: "Clicks divided by times shown: of every 100 people who saw it, how many clicked." },
  email_bounce_rate: {
    plain: "Emails that could not be delivered",
    explanation: "The share of emails the receiving server refused for good (hard bounces).",
  },
  email_complaint_rate: { plain: "Emails marked as spam", explanation: "The share of delivered emails that someone reported as spam." },
  email_delivery_rate: { plain: "Emails delivered", explanation: "The share of emails sent that reached the inbox server." },
  email_soft_bounce_rate: {
    plain: "Emails refused for now",
    explanation: "The share of emails a server refused for the moment, for example because a mailbox was full.",
  },
  engaged_sessions: {
    plain: "Visits where people did something",
    explanation: "Visits that lasted a while, viewed two pages or ended in a key action (Google Analytics).",
  },
  er_impressions: {
    plain: "Likes, comments and shares per view",
    explanation: "Interactions divided by times shown (engagement rate by impressions).",
  },
  er_reach: {
    plain: "Likes, comments and shares per person",
    explanation: "Interactions divided by people reached (engagement rate by reach).",
  },
  field_cls_p75_desktop: {
    plain: "Layout jumps on computers, real visitors",
    explanation: "How much pages jumped around while loading for 3 in 4 real visits on computers.",
  },
  field_cls_p75_phone: {
    plain: "Layout jumps on phones, real visitors",
    explanation: "How much pages jumped around while loading for 3 in 4 real visits on phones.",
  },
  field_inp_p75_desktop: {
    plain: "Response to clicks on computers, real visitors",
    explanation: "How quickly pages reacted to clicks and typing for 3 in 4 real visits on computers.",
  },
  field_inp_p75_phone: {
    plain: "Response to taps on phones, real visitors",
    explanation: "How quickly pages reacted to taps for 3 in 4 real visits on phones.",
  },
  field_lcp_p75_desktop: {
    plain: "Loading time on computers, real visitors",
    explanation: "How long the main content took to appear for 3 in 4 real visits on computers.",
  },
  field_lcp_p75_phone: {
    plain: "Loading time on phones, real visitors",
    explanation: "How long the main content took to appear for 3 in 4 real visits on phones.",
  },
  ad_spend: { plain: "Ad spend", explanation: "What your ad accounts reported spending; the newest days may still change." },
  contribution_after_ad_spend: { plain: "Left after costs", explanation: "The margin your orders made, minus what the ads cost." },
  first_party_roas: {
    plain: "Your own sales for each unit spent on ads",
    explanation: "Your own sales credited to an ad channel, divided by what that channel spent.",
  },
  first_party_attributed_revenue: {
    plain: "Sales credited to marketing",
    explanation: "Sales from your own records that your tracking credits to a post, ad or email.",
  },
  first_party_revenue: { plain: "Revenue from your own records", explanation: "Sales as your own systems record them, not as an ad platform claims them." },
  gsc_clicks_non_brand: {
    plain: "Clicks from Google, not for your name",
    explanation: "Unpaid clicks from Google searches that did not include your brand name.",
  },
  hunted_leads: { plain: "Leads found", explanation: "People already talking to you whom Lead Hunter saw as a likely buyer for the first time." },
  impressions: { plain: "Times shown", explanation: "How many times your ad, post or page appeared on someone's screen, counting repeats." },
  lab_cls_desktop: { plain: "Layout jumps on computers, test load", explanation: "How much one test load of a page jumped around on a computer." },
  lab_cls_phone: { plain: "Layout jumps on phones, test load", explanation: "How much one test load of a page jumped around on a phone." },
  lab_lcp_desktop: { plain: "Loading time on computers, test load", explanation: "How long the main content took to appear in one test load on a computer." },
  lab_lcp_phone: { plain: "Loading time on phones, test load", explanation: "How long the main content took to appear in one test load on a phone." },
  lab_tbt_desktop: { plain: "Frozen time on computers, test load", explanation: "How long one test load kept the page too busy to respond on a computer." },
  lab_tbt_phone: { plain: "Frozen time on phones, test load", explanation: "How long one test load kept the page too busy to respond on a phone." },
  landing_key_event_rate: {
    plain: "Key actions per visit to a landing page",
    explanation: "Bookings, sign-ups and other key actions divided by visits to the page people arrived on.",
  },
  landing_key_events: {
    plain: "Key actions from landing pages",
    explanation: "Bookings, sign-ups and other key actions by people who arrived on these pages.",
  },
  landing_sessions: { plain: "Visits to landing pages", explanation: "Visits that started on the page people arrived on from an ad, email or search." },
  marketing_roi: {
    plain: "Extra profit from marketing",
    explanation: "Profit that marketing added, measured against a comparison, divided by what it cost.",
  },
  mer: { plain: "Sales for each unit spent on marketing", explanation: "All revenue divided by all marketing spend, across every channel." },
  net_sentiment: { plain: "How people feel about you", explanation: "Happy mentions minus unhappy ones, as a share of all mentions." },
  leads_won: { plain: "Leads won", explanation: "Leads who bought, or that someone marked as won." },
  nps: { plain: "Would recommend you", explanation: "Promoters minus detractors from the 0 to 10 'would you recommend us' question (NPS)." },
  organic_sessions: { plain: "Unpaid visits", explanation: "Website visits from people who found you without an ad." },
  page_clicks: { plain: "Clicks from Google to a page", explanation: "Unpaid clicks from Google search results to one page." },
  page_ctr: { plain: "Click rate from Google to a page", explanation: "Of every 100 times a page was shown in Google, how many led to a click." },
  page_impressions: { plain: "Times a page was shown in Google", explanation: "How often one page appeared in Google's unpaid results." },
  page_search_position: { plain: "Place in Google, one page", explanation: "Where one page appears in Google's results on average; 1 is the top." },
  payback_days: { plain: "Days to earn back a customer's cost", explanation: "How long a new customer takes to bring in what it cost to win them." },
  publishing_success_rate: { plain: "Posts published without a problem", explanation: "The share of posts that the platform confirmed as published." },
  qa_first_pass_rate: { plain: "Content approved first time", explanation: "The share of content approved without being sent back for changes." },
  qualified_leads: { plain: "Good leads", explanation: "Enquiries your team judged worth following up." },
  query_page_clicks: { plain: "Clicks from a Google search to a page", explanation: "Unpaid clicks from one search phrase to one page of your site." },
  query_page_impressions: {
    plain: "Times a page was shown for a Google search",
    explanation: "How often one page of your site appeared for one search phrase.",
  },
  query_page_position: {
    plain: "Place in Google, one page for one search",
    explanation: "Where one page appears on average for one search phrase; 1 is the top.",
  },
  ready_leads: { plain: "Leads ready to buy", explanation: "How many leads Lead Hunter had at ready to buy that day, counted once a day." },
  repeat_purchase_rate: { plain: "Customers who buy again", explanation: "The share of customers who bought more than once." },
  review_rating: { plain: "Average review rating", explanation: "The average star rating in your reviews." },
  roas: { plain: "Sales for each unit spent on ads", explanation: "Revenue the platforms credit to ads divided by what the ads cost." },
  search_query_clicks: { plain: "Clicks from a Google search", explanation: "Unpaid clicks to your site from one search phrase." },
  search_query_ctr: { plain: "Click rate for a Google search", explanation: "Of every 100 times you were shown for a phrase, how many led to a click." },
  search_query_impressions: { plain: "Times shown for a Google search", explanation: "How often your site appeared for one search phrase." },
  search_query_position: { plain: "Place in Google, one search", explanation: "Where your site appears on average for one search phrase; 1 is the top." },
  sessions: { plain: "Website visits", explanation: "Visits to your website; one person can make several." },
  share_of_voice: { plain: "Your share of the conversation", explanation: "Your mentions or ad views as a share of yours and your competitors' together." },
  unique_reach: { plain: "People reached", explanation: "How many different people saw it at least once, counted per platform." },
};

/** Plain names for the registry's categories, which group the numbers in pickers. */
export const KPI_CATEGORY: Record<string, string> = {
  efficiency: "Cost and return",
  engagement: "Clicks and interactions",
  leads: "Leads",
  operations: "How the work runs",
  reach: "Who saw it",
  reputation: "Reputation",
  retention: "Keeping customers",
  revenue: "Revenue",
  search: "Google search",
  site_health: "Website speed",
  traffic: "Website visits",
};

/**
 * The one name of a registry number, used everywhere a number is shown or picked (goals,
 * campaigns, the calendar, the campaign creator, scheduled tasks, Results): its plain words
 * when it has them, else its glossary name, else the registry's.
 */
export function kpiName(key: string, registryName?: string): string {
  const own = (GLOSSARY as Record<string, { plain: string }>)[key];
  return KPI_WORDS[key]?.plain ?? own?.plain ?? registryName ?? glossaryEntry(key)?.plain ?? key.replaceAll("_", " ");
}

/** The same name as `kpiName` (saved reports and their picker call it this). */
export const resultsName = kpiName;

export function categoryName(category: string): string {
  return KPI_CATEGORY[category] ?? category.replaceAll("_", " ");
}

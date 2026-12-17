/**
 * Plain words for the terms Google, Meta and marketers use (owner, 2026-12-17: "Even
 * terms used on Google, Meta and other platforms should be simplified, so that a new
 * business can also understand it"). The app says `plain`; the `Term` component keeps
 * the platform's own `term` and a one-line `explanation` a hover, focus or tap away.
 */
export interface GlossaryEntry {
  /** What the app says. */
  plain: string;
  /** What the platform calls it. */
  term: string;
  /** One sentence for someone new to marketing. */
  explanation: string;
}

export const GLOSSARY = {
  impressions: {
    plain: "Times shown",
    term: "Impressions",
    explanation: "How many times your ad, post or page appeared on someone's screen, counting repeats.",
  },
  reach: {
    plain: "People reached",
    term: "Reach",
    explanation: "How many different people saw it at least once.",
  },
  clicks: {
    plain: "Clicks",
    term: "Clicks",
    explanation: "How many times people clicked through to your site or offer.",
  },
  ctr: {
    plain: "How often people clicked",
    term: "CTR (click-through rate)",
    explanation: "Clicks divided by times shown: of every 100 people who saw it, how many clicked.",
  },
  cpc: {
    plain: "Cost per click",
    term: "CPC (cost per click)",
    explanation: "What you paid on average each time someone clicked your ad.",
  },
  cpm: {
    plain: "Cost per 1,000 views",
    term: "CPM (cost per mille)",
    explanation: "What you paid for your ad to be shown 1,000 times.",
  },
  conversions: {
    plain: "Results",
    term: "Conversions",
    explanation: "The actions you count as success, such as a booking, a sign-up or a call.",
  },
  conversion_rate: {
    plain: "How often visits turn into results",
    term: "Conversion rate",
    explanation: "Of every 100 visits or clicks, how many ended in a booking, sign-up or other result.",
  },
  cpa: {
    plain: "Cost per result",
    term: "CPA (cost per acquisition)",
    explanation: "What you paid on average for each booking, sign-up or other result.",
  },
  roas: {
    plain: "Sales for each unit spent on ads",
    term: "ROAS (return on ad spend)",
    explanation: "Revenue from ads divided by what the ads cost: 4 means 4 in sales for every 1 spent.",
  },
  bounce_rate: {
    plain: "Visitors who left at once",
    term: "Bounce rate",
    explanation: "The share of visits where someone saw one page and left without doing anything.",
  },
  sessions: {
    plain: "Visits",
    term: "Sessions",
    explanation: "A visit to your website; one person can make several.",
  },
  organic: {
    plain: "Unpaid",
    term: "Organic",
    explanation: "People who found you without an ad, for example through search results or a shared post.",
  },
  serp: {
    plain: "Search results page",
    term: "SERP (search engine results page)",
    explanation: "The page of results Google shows after someone searches.",
  },
  position: {
    plain: "Place in search results",
    term: "Average position",
    explanation: "Where your page appears in Google's results on average; 1 is the top.",
  },
  search_console: {
    plain: "Google search data",
    term: "Google Search Console",
    explanation: "Google's free tool that shows which searches bring people to your website.",
  },
  ga4: {
    plain: "Website visits data",
    term: "Google Analytics 4 (GA4)",
    explanation: "Google's free tool that counts visits and what people do on your website.",
  },
  pixel: {
    plain: "Website tracking code",
    term: "Meta Pixel",
    explanation: "A small piece of code from Meta that tells your ads which visitors booked or signed up.",
  },
  lookalike: {
    plain: "People like your customers",
    term: "Lookalike audience",
    explanation: "Meta finds new people who resemble a list of your existing customers.",
  },
  ad_set: {
    plain: "Ad group",
    term: "Ad set (Meta) or ad group (Google)",
    explanation: "A bundle of ads that share one budget, schedule and audience.",
  },
  campaign_objective: {
    plain: "What the ads should achieve",
    term: "Campaign objective",
    explanation: "The result you ask the platform to aim for, such as visits, leads or sales.",
  },
  audience: {
    plain: "Customer group",
    term: "Audience",
    explanation: "A group of people you want to reach, described by place, interests or past actions.",
  },
  cpl: {
    plain: "Cost per lead",
    term: "CPL (cost per lead)",
    explanation: "What you paid on average for each enquiry or sign-up from a possible customer.",
  },
  cac: {
    plain: "Cost to win a customer",
    term: "CAC (customer acquisition cost)",
    explanation: "All marketing spend divided by the number of new customers it brought.",
  },
  kpi: {
    plain: "Number to track",
    term: "KPI (key performance indicator)",
    explanation: "A number that shows whether you are getting closer to a goal.",
  },
  core_web_vitals: {
    plain: "Page speed and stability",
    term: "Core Web Vitals",
    explanation: "Google's measures of how fast your pages load and how steady they are while loading.",
  },
  engagement_rate: {
    plain: "How much people interacted",
    term: "Engagement rate",
    explanation: "Likes, comments, shares and saves as a share of the times your posts were shown or the people reached.",
  },
  engaged_sessions: {
    plain: "Visits where people stayed",
    term: "Engaged sessions (GA4)",
    explanation: "Visits that lasted over 10 seconds, viewed two pages or ended in a result, as Google Analytics counts them.",
  },
} as const satisfies Record<string, GlossaryEntry>;

export type GlossaryKey = keyof typeof GLOSSARY;

/** KPI registry keys explained by an entry under another key. */
const KPI_TERMS: Record<string, GlossaryKey> = {
  avg_search_position: "position",
  page_search_position: "position",
  search_query_position: "position",
  page_ctr: "ctr",
  search_query_ctr: "ctr",
  page_impressions: "impressions",
  search_query_impressions: "impressions",
  unique_reach: "reach",
  page_clicks: "clicks",
  search_query_clicks: "clicks",
  landing_sessions: "sessions",
  er_impressions: "engagement_rate",
  er_reach: "engagement_rate",
};

/** The entry for a term or KPI registry key (such as `ctr` or `page_ctr`), when there is one. */
export function glossaryEntry(key: string): GlossaryEntry | undefined {
  const entries: Record<string, GlossaryEntry> = GLOSSARY;
  return entries[key] ?? entries[KPI_TERMS[key] ?? ""];
}

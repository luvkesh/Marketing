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
  // Planning and making content (Goals, Strategy, Ideas, Campaigns, Calendar, Studio,
  // Media library, Research, Knowledge).
  baseline: {
    plain: "Starting point",
    term: "Baseline",
    explanation: "Where the number stands before you start, so progress can be measured against it.",
  },
  floor: {
    plain: "Lowest acceptable",
    term: "Floor",
    explanation: "The value the number should never fall below while you chase the target.",
  },
  objective_weights: {
    plain: "How much each goal matters",
    term: "Objective weights",
    explanation: "Your goals' shares of 100%; the AI favours work for the goals with the larger share.",
  },
  content_pillar: {
    plain: "Main theme",
    term: "Content pillar",
    explanation: "One of a few big themes your posts keep coming back to, such as tips, offers or stories.",
  },
  content_mix: {
    plain: "Share of posts",
    term: "Content mix target",
    explanation: "Roughly what part of all your posts each main theme should take up.",
  },
  opportunity_score: {
    plain: "Ranking score",
    term: "Opportunity score",
    explanation: "Points from 0 to 100 worked out by fixed rules from your goals, research and ratings.",
  },
  coverage: {
    plain: "How much is known",
    term: "Score coverage",
    explanation: "The share of the scoring that has information behind it; unknown parts are left out, not zero.",
  },
  flight: {
    plain: "Short burst",
    term: "Flight",
    explanation: "A short run of a campaign with its own dates, such as a two-week sale inside a season.",
  },
  brief: {
    plain: "Brief",
    term: "Creative brief",
    explanation: "Short instructions for a piece of content: the topic, the key messages and what readers should do.",
  },
  cta: {
    plain: "What readers should do",
    term: "CTA (call to action)",
    explanation: "The one action you ask for, such as Book now or Call us.",
  },
  master_content: {
    plain: "Main version",
    term: "Master content",
    explanation: "The core text written once, before it is tailored for each channel.",
  },
  adaptation: {
    plain: "Channel version",
    term: "Channel adaptation",
    explanation: "The main version rewritten to fit one channel and format, such as an Instagram post.",
  },
  qa: {
    plain: "Checks",
    term: "QA (quality assurance)",
    explanation: "Automatic checks for banned words, unsupported figures, format limits and media rights.",
  },
  claim: {
    plain: "Approved statement",
    term: "Claim",
    explanation: "A fact or promise about the business, such as a price or a rating, that someone has checked.",
  },
  disclosure: {
    plain: "Required small print",
    term: "Disclosure",
    explanation: "Words that must appear next to a statement, such as Terms apply or Prices from.",
  },
  licence: {
    plain: "Right to use",
    term: "Licence",
    explanation: "Proof that you own a picture or are allowed to use it, and where and until when.",
  },
  evidence_grade: {
    plain: "How strong the evidence is",
    term: "Evidence grade",
    explanation: "A for your own measured numbers down to D for an unchecked claim.",
  },
  robots_txt: {
    plain: "Site's reading rules",
    term: "robots.txt",
    explanation: "A file on a website that says which pages automated readers may open.",
  },
  semantic_search: {
    plain: "Search by meaning",
    term: "Semantic search",
    explanation: "Finds passages about the same idea even when they use different words.",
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
};

/** The entry for a term or KPI registry key (such as `ctr` or `page_ctr`), when there is one. */
export function glossaryEntry(key: string): GlossaryEntry | undefined {
  const entries: Record<string, GlossaryEntry> = GLOSSARY;
  return entries[key] ?? entries[KPI_TERMS[key] ?? ""];
}

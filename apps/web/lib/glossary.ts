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
  // Reach customers and Results & money pages (ads, website, email, WhatsApp, comments,
  // budgets, costs) and the classifications every number carries.
  measured: {
    plain: "Measured",
    term: "Measured",
    explanation: "Reported directly by the platform or your own records.",
  },
  calculated: {
    plain: "Calculated",
    term: "Calculated",
    explanation: "Worked out by the app from measured numbers with a fixed, published formula.",
  },
  estimated: {
    plain: "Estimate",
    term: "Estimated",
    explanation: "Not measured directly, so it may be off; the platform may still correct it.",
  },
  forecast: {
    plain: "Forecast",
    term: "Forecast",
    explanation: "What the number is expected to be; it has not happened yet.",
  },
  proxy: {
    plain: "Stand-in",
    term: "Proxy",
    explanation: "A related number used because the one you asked for cannot be measured.",
  },
  provisional: {
    plain: "May still change",
    term: "Provisional",
    explanation: "Google, Meta or another source can still revise this number, usually for the last few days.",
  },
  stale: {
    plain: "Out of date",
    term: "Stale data",
    explanation: "Not refreshed from its source in the expected time, so it may be behind.",
  },
  frequency: {
    plain: "Times each person saw it",
    term: "Frequency",
    explanation: "Times shown divided by people reached: how often the same person saw your ad.",
  },
  learning_phase: {
    plain: "Settling-in period",
    term: "Learning phase",
    explanation: "After a launch, Google or Meta tests who to show the ad to; big changes start this again.",
  },
  creative: {
    plain: "Ad content",
    term: "Creative",
    explanation: "The words, pictures or video people see in an ad.",
  },
  attribution: {
    plain: "Who gets the credit",
    term: "Attribution",
    explanation: "The rule that decides which ad, post or email gets the credit for a booking or sign-up.",
  },
  ad_account: {
    plain: "Ad account",
    term: "Ad account (Meta) or Google Ads account",
    explanation: "Where your ads run and are paid for on Google or Meta.",
  },
  daily_budget: {
    plain: "Each day",
    term: "Daily budget",
    explanation: "The most the platform should spend on the campaign in one day; some days may go a little over.",
  },
  lifetime_budget: {
    plain: "In total",
    term: "Lifetime budget",
    explanation: "The most the platform should spend from the first day to the last.",
  },
  targeting: {
    plain: "Who sees the ads",
    term: "Targeting",
    explanation: "The places, languages and ages you ask Google or Meta to show the ads to.",
  },
  lcp: {
    plain: "Loading time",
    term: "LCP (Largest Contentful Paint)",
    explanation: "How long until the biggest thing on the page, such as the main picture or headline, appears.",
  },
  inp: {
    plain: "Response to taps",
    term: "INP (Interaction to Next Paint)",
    explanation: "How quickly the page reacts after someone taps, clicks or types.",
  },
  cls: {
    plain: "Layout jumps",
    term: "CLS (Cumulative Layout Shift)",
    explanation: "How much things on the page jump around while it loads; lower is steadier.",
  },
  tbt: {
    plain: "Frozen time",
    term: "TBT (Total Blocking Time)",
    explanation: "How long a test load kept the page too busy to respond to a tap or click.",
  },
  field_data: {
    plain: "Real visitors",
    term: "Field data (Chrome UX Report)",
    explanation: "What real Chrome users experienced on your site over the last 28 days.",
  },
  lab_data: {
    plain: "Test load",
    term: "Lab data (PageSpeed Insights)",
    explanation: "One test load of a page by Google's tool, handy for checking a fix straight away.",
  },
  p75: {
    plain: "3 in 4 visits",
    term: "75th percentile",
    explanation: "Three of every four visits were this fast or faster; Google judges pages by it.",
  },
  seo: {
    plain: "Showing up in Google",
    term: "SEO (search engine optimisation)",
    explanation: "Work that helps your pages appear higher in Google's unpaid results.",
  },
  cms: {
    plain: "Website editor",
    term: "CMS (content management system)",
    explanation: "The tool your website is built and edited in, such as WordPress or Shopify.",
  },
  site_audit: {
    plain: "Health check",
    term: "Technical SEO audit",
    explanation: "A check of every page read for errors, broken links and missing titles or descriptions.",
  },
  meta_description: {
    plain: "Search result description",
    term: "Meta description",
    explanation: "The short text Google may show under your page's title in search results.",
  },
  title_tag: {
    plain: "Title in search results",
    term: "Title tag",
    explanation: "The page's name in the browser tab, and the headline Google usually shows for it.",
  },
  canonical: {
    plain: "Main address of a page",
    term: "Canonical URL",
    explanation: "The address you tell Google is the main one when a page can be reached at several.",
  },
  noindex: {
    plain: "Hidden from Google",
    term: "noindex",
    explanation: "A tag that asks Google to keep the page out of its search results.",
  },
  sitemap: {
    plain: "List of your pages",
    term: "Sitemap",
    explanation: "A file that lists your website's pages so that Google can find them all.",
  },
  key_events: {
    plain: "Key actions",
    term: "Key events (Google Analytics)",
    explanation: "Actions you marked as important in Google Analytics, such as a booking or a sign-up.",
  },
  landing_page: {
    plain: "Landing page",
    term: "Landing page",
    explanation: "The page people arrive on from an ad, an email or a search result.",
  },
  engagement: {
    plain: "Likes, comments and shares",
    term: "Engagement",
    explanation: "How people interact with a post: likes, comments, shares, saves and clicks.",
  },
  sentiment: {
    plain: "Mood",
    term: "Sentiment",
    explanation: "Whether a message sounds happy, neutral or unhappy.",
  },
  bounce: {
    plain: "Could not be delivered",
    term: "Bounce (hard or soft)",
    explanation: "The receiving server refused the email: for good (hard) or for now (soft).",
  },
  spam_complaint: {
    plain: "Marked as spam",
    term: "Spam complaint",
    explanation: "Someone pressed Report spam on your email; too many hurt future delivery.",
  },
  suppression: {
    plain: "Do-not-contact list",
    term: "Suppression list",
    explanation: "Addresses and numbers the app never messages, such as people who unsubscribed.",
  },
  opt_in: {
    plain: "Permission to message",
    term: "Opt-in (consent)",
    explanation: "A person's clear yes to get your emails or WhatsApp messages.",
  },
  sender_domain: {
    plain: "Sending address check",
    term: "Sender authentication (SPF, DKIM, DMARC)",
    explanation: "Records on your domain that prove your emails really come from you.",
  },
  whatsapp_template: {
    plain: "Pre-approved message",
    term: "Message template",
    explanation: "A message WhatsApp approves in advance; you need one to start a chat or follow up later.",
  },
  template_category: {
    plain: "Message type",
    term: "Template category",
    explanation: "WhatsApp's label for what a template is for (marketing, utility or login); it sets the price.",
  },
  quality_rating: {
    plain: "WhatsApp's quality score",
    term: "Quality rating",
    explanation: "WhatsApp's grade for how people react to your messages; a low one can limit sending.",
  },
  service_window: {
    plain: "24-hour reply window",
    term: "Customer service window",
    explanation: "For 24 hours after a customer writes, you may reply freely; after that, only approved messages.",
  },
  tokens: {
    plain: "AI usage",
    term: "Tokens",
    explanation: "The pieces of text an AI model reads and writes; AI providers charge by them.",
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
  mer: {
    plain: "Sales for each unit of all marketing",
    term: "MER (marketing efficiency ratio)",
    explanation: "All your sales divided by all marketing cost: 3 means 3 in sales for every 1 spent.",
  },
  contribution: {
    plain: "Left after costs",
    term: "Contribution (margin after marketing)",
    explanation: "The margin your orders made, minus what the ads cost.",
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
  first_party_roas: "roas",
  contribution_after_ad_spend: "contribution",
  er_impressions: "engagement_rate",
  er_reach: "engagement_rate",
};

/** The entry for a term or KPI registry key (such as `ctr` or `page_ctr`), when there is one. */
export function glossaryEntry(key: string): GlossaryEntry | undefined {
  const entries: Record<string, GlossaryEntry> = GLOSSARY;
  return entries[key] ?? entries[KPI_TERMS[key] ?? ""];
}

/**
 * Plain names for the keys the API uses for departments and actions (owner, 2026-12-17:
 * "the app should not use too much jargon"). Pages show these; the API's own key stays
 * one hover away where a marketer or an auditor may need it.
 */

/** organic_social → "Organic social"; ads.pause → "Ads · pause". */
export function words(key: string): string {
  const text = key
    .replaceAll("_", " ")
    .replaceAll(".", " · ")
    .replace(/\b(seo|cmo|crm|kpi|ai)\b/g, (w) => w.toUpperCase());
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** What each department of the AI team does, in everyday words, and its marketing name. */
export const DEPARTMENTS: Record<string, { name: string; term: string }> = {
  executive_strategy: { name: "Strategy", term: "Executive strategy" },
  research: { name: "Research", term: "Research and intelligence" },
  content_strategy: { name: "Content planning", term: "Content strategy" },
  creative_production: { name: "Content creation", term: "Creative production" },
  qa_governance: { name: "Quality checks", term: "QA and brand governance" },
  organic_social: { name: "Social posts", term: "Organic social" },
  website_seo: { name: "Website and search", term: "Website, SEO and owned media" },
  paid_media: { name: "Paid ads", term: "Paid media" },
  community: { name: "Comments and reviews", term: "Community and reputation" },
  analytics: { name: "Reporting", term: "Analytics" },
  experimentation: { name: "Tests", term: "Experimentation" },
  governance: { name: "Controls", term: "Governance" },
};

export const departmentName = (key: string): string => DEPARTMENTS[key]?.name ?? words(key);

/** The marketing name of a department, for a `Term`; undefined when the plain name is the same. */
export function departmentTerm(key: string): string | undefined {
  const d = DEPARTMENTS[key];
  return d && d.term !== d.name ? d.term : undefined;
}

/** What each action the AI may ask for does (mos.governance.catalog), verb first. */
export const ACTION_NAMES: Record<string, string> = {
  "content.publish": "Publish content",
  "content.edit_published": "Edit published content",
  "content.delete": "Delete published content",
  "content.listing_post": "Post an offer or update on Google",
  "content.listing_hours": "Change opening hours on Google",
  "content.listing_photo": "Add a photo on Google",
  "community.reply": "Reply to a comment",
  "community.message_reply": "Reply to a private message",
  "community.hide_comment": "Hide a comment",
  "community.review_reply": "Reply to a review",
  "community.external_reply": "Reply in an outside community",
  "email.send": "Send an email campaign",
  "email.test_send": "Send a test email to yourself",
  "email.approval_digest": "Email the list of approvals waiting",
  "whatsapp.approval_digest": "Send the list of approvals waiting on WhatsApp",
  "email.daily_grow": "Email The Daily Grow, the morning page",
  "whatsapp.broadcast": "Send a WhatsApp broadcast",
  "whatsapp.template_submit": "Submit a WhatsApp template for Meta's review",
  "whatsapp.reply": "Reply on WhatsApp",
  "website.content_update": "Change a website page",
  "website.publish_new_page": "Publish a new website page",
  "website.sitemap_submit": "Send your sitemap to search engines",
  "website.indexnow_notify": "Tell search engines about a page",
  "ads.create_campaign": "Launch an ad campaign",
  "ads.pause": "Pause ads",
  "ads.resume": "Restart paused ads",
  "ads.budget_change": "Change an ad budget",
  "ads.creative_swap": "Change an ad's picture or words",
  "ads.audience_change": "Change who an ad reaches",
  "experiment.start": "Start a test",
  "strategy.revise": "Revise the strategy",
  "calendar.revise_future": "Change planned calendar entries",
  "calendar.plan_month": "Plan a month of content",
  "integration.connect": "Connect an account",
  "integration.revoke": "Disconnect an account",
  "integration.crm_sync": "Sync contacts with your CRM",
};

/** "content.publish" → "Publish content"; an action not listed reads "Content · publish". */
export const actionName = (key: string): string => ACTION_NAMES[key] ?? words(key);

/**
 * The first letter of a name, for an avatar: a whole character (an emoji or an accented letter
 * stays whole, never half of a surrogate pair), in capitals; "?" for an empty name.
 */
export function initial(name: string): string {
  const text = name.trim();
  const first = new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(text)[Symbol.iterator]().next().value;
  return first ? first.segment.toUpperCase() : "?";
}

/** Whether `name` is already one of `names`, ignoring case and extra spaces ("T2B Co" and "t2b  co"). */
export function sameName(name: string, names: readonly string[]): boolean {
  const key = (n: string) => n.trim().replace(/\s+/g, " ").toLowerCase();
  return names.some((n) => key(n) === key(name));
}

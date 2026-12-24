/**
 * What an ad request asks for, in plain words, for the Approvals pages (finding A04): the
 * launch of a paid campaign or a decision about one carries the product's own payload
 * (`mos.connectors.ads`), with money in minor units and the platform's objective codes.
 * Shown raw, "amount_minor 200000" reads as ₹2,00,000 when it is ₹2,000. Here money is
 * formatted, the objective is in words, days are days and the ad account is named.
 */
import { audienceLine, objectiveName } from "./ads";
import { formatDay } from "./budgets";
import { formatMinor } from "./money";

/** An ad account by id, as the integrations list names it. */
export type AccountNames = ReadonlyMap<string, { platform: string; display_name: string }>;

const record = (v: unknown): Record<string, unknown> => (typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);

/** "₹2,000.00 a day" / "₹20,000.00 in total". */
function budgetWords(kind: unknown, minor: number, currency: string): string {
  return `${formatMinor(minor, currency)} ${kind === "daily" ? "a day" : "in total"}`;
}

function days(first: unknown, last: unknown): string | null {
  const a = str(first);
  const b = str(last);
  if (!a || !b) return null;
  return a === b ? formatDay(a) : `${formatDay(a)} to ${formatDay(b)}`;
}

/** The most it may cost, from the request's `spend` (what the gateway holds in your budgets). */
function mostWords(spend: Record<string, unknown>): string | null {
  const currency = str(spend.currency);
  const total = num(spend.total_minor);
  if (!currency || total === null) return null;
  const perDay = num(spend.per_day_minor);
  const day = perDay !== null ? ` (at most ${formatMinor(perDay, currency)} on any one day)` : "";
  return `${formatMinor(total, currency)}${day}, set aside in your budgets`;
}

/**
 * The rows of an ad request (label, value) in plain words, or null for any other action
 * (the generic rows then apply). `campaignName` names the campaign a decision is about.
 */
export function adRequestEntries(
  actionType: string,
  payload: Record<string, unknown>,
  target: Record<string, unknown>,
  accounts: AccountNames,
  platformLabel: (platform: string) => string,
  campaignName?: string | null,
): [string, string][] | null {
  if (!actionType.startsWith("ads.")) return null;
  const out: [string, string][] = [];
  const spend = record(payload.spend);
  const currency = str(spend.currency) ?? str(payload.currency);
  const name = str(payload.name) ?? campaignName ?? null;
  if (name) out.push(["Campaign", name]);
  const accountId = str(target.integration_account_id);
  const account = accountId ? accounts.get(accountId) : undefined;
  const platform = str(target.platform);
  if (account) out.push(["Ad account", `${platformLabel(account.platform)}: ${account.display_name}`]);
  else if (platform) out.push(["Ad account", platformLabel(platform)]);
  const objective = str(payload.objective);
  if (objective) out.push(["Aim", objectiveName(objective)]);
  const budget = record(payload.budget);
  const amount = num(budget.amount_minor);
  if (amount !== null && currency) {
    const previous = num(budget.previous_minor);
    out.push([
      actionType === "ads.budget_change" ? "New budget" : "Budget",
      previous !== null
        ? `${budgetWords(budget.kind, amount, currency)} (was ${budgetWords(budget.kind, previous, currency)})`
        : budgetWords(budget.kind, amount, currency),
    ]);
  }
  const span = days(payload.first_day, payload.last_day);
  if (span) out.push([actionType === "ads.budget_change" ? "From" : "Days", span]);
  const most = mostWords(spend);
  if (most) out.push(["Most it can cost", most]);
  const audience = record(payload.audience ?? record(payload.ad_group).audience);
  if (Object.keys(audience).length) out.push(["Who sees it", audienceLine(audience)]);
  const ad = record(record(payload.ad).creative);
  const words = str(ad.text);
  if (words) out.push(["Ad text", words]);
  const link = str(ad.link);
  if (link) out.push(["Ad links to", link]);
  if (actionType === "ads.pause") out.push(["What happens", "The campaign stops showing ads and spending until it is resumed."]);
  if (actionType === "ads.resume") out.push(["What happens", "The campaign starts showing ads and spending again, within its budget."]);
  return out;
}

/** What became of an approved ad request that has not run yet: it goes ahead shortly. */
export const AD_WAITING_TEXT = "Approved. It goes ahead within a minute or so; this page shows the result once it is done.";

import { count } from "@/lib/numbers";
/**
 * Plain words for community threads (growth backlog 6.8): why a thread was found and what
 * its platform counts, without the product's own short codes.
 */
const MATCH_KIND: Record<string, string> = {
  term: "mentions",
  product: "names your product",
  category: "is about",
};

/** "term:visa" → "mentions “visa”"; anything without a known kind is shown as it is. */
export function matchReason(raw: string): string {
  const at = raw.indexOf(":");
  const kind = at === -1 ? undefined : MATCH_KIND[raw.slice(0, at)];
  return kind ? `${kind} “${raw.slice(at + 1)}”` : raw;
}

/** "mentions “visa”, names your product “Goa flights”", or "no topic" when nothing matched. */
export const matchLine = (matched: readonly string[]): string => matched.map(matchReason).join(", ") || "no topic";

const COUNT_WORDS: Record<string, [string, string]> = {
  score: ["point", "points"],
  comments: ["comment", "comments"],
  replies: ["reply", "replies"],
  answers: ["answer", "answers"],
  views: ["view", "views"],
  reactions: ["reaction", "reactions"],
};

/** What the platform counts on a thread: "11 points · 33 comments" (Reddit's score is points). */
export function engagementLine(engagement: Record<string, unknown>): string {
  return Object.entries(engagement)
    .map(([key, value]) => {
      const words = COUNT_WORDS[key];
      const n = typeof value === "number" ? count(value) : String(value);
      return `${n} ${words ? (value === 1 ? words[0] : words[1]) : key.replaceAll("_", " ")}`;
    })
    .join(" · ");
}

/**
 * What a platform still needs before it can be read, as the API says it, without the
 * product's internal decision numbers ("(open decision OD-04)").
 */
export const missingNote = (raw: string): string => raw.replace(/\s*\(open decision OD-\d+\)/g, "").trim();

/** Which threads the list shows: new ones, answered ones (a reply posted), or the ones set aside. */
export function threadView(value: string | undefined): "new" | "answered" | "dismissed" {
  return value === "answered" || value === "dismissed" ? value : "new";
}

/** After a read: what was new, and how many of the community's new threads are about the
 * brand's topics (only those are listed; a thread that matches none of them is not). */
export function readLine(found: { new: number; known: number }, listed: number | null): string {
  const head = `Read: ${found.new} new thread${found.new === 1 ? "" : "s"}, ${found.known} seen before.`;
  if (listed === null) return head;
  const about = listed === 1 ? "1 thread from this community is" : `${listed} threads from this community are`;
  return `${head} ${about} about your topics; the others match none of them, so they are not listed.`;
}

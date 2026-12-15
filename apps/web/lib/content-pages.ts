import type { Schemas } from "@mos/api-client";
import type { Tone } from "@mos/ui";

import type { PostMark } from "./publishing";

/** A site page drafted from approved website content (backlog 6.4.1, 6.4.2). */
export type ContentPage = Schemas["ContentPageOut"];
type Status = ContentPage["status"];

/** What the calendar shows for an entry's page; superseded drafts show nothing. */
const MARK: Record<Status, PostMark | null> = {
  draft: { label: "Page drafted", tone: "neutral" },
  in_review: { label: "Page in review", tone: "info" },
  approved: { label: "Page approved", tone: "accent" },
  rejected: { label: "Page rejected", tone: "danger" },
  superseded: null,
  queued: { label: "Page going live", tone: "info" },
  awaiting_approval: { label: "Page awaiting approval", tone: "warning" },
  unknown: { label: "Page being checked", tone: "warning" },
  published: { label: "Page live, verified", tone: "success" },
  failed: { label: "Page needs a person", tone: "danger" },
  rolled_back: { label: "Page rolled back", tone: "neutral" },
};

export function pageMark(status: Status): PostMark | null {
  return MARK[status];
}

/** The newest page of each calendar entry (rows come newest first). */
export function pageMarks(rows: readonly Pick<ContentPage, "calendar_entry_id" | "status">[]): Map<string, PostMark> {
  const out = new Map<string, PostMark>();
  for (const r of rows) {
    if (out.has(r.calendar_entry_id)) continue;
    const mark = MARK[r.status];
    if (mark) out.set(r.calendar_entry_id, mark);
  }
  return out;
}

/** A change that still holds the content's page: another draft elsewhere is refused. */
const FREED: ReadonlySet<string> = new Set(["rejected", "superseded", "failed", "rolled_back"]);

export function holdsPage(change: { status: string }): boolean {
  return !FREED.has(change.status);
}

/** The CMS kind a website format becomes when the person does not pick one. */
export const FORMAT_KIND: Record<string, string> = { blog_post: "post", landing_page: "page" };

/** The address a slug made from the title would get, as the API makes it. */
export function slugOf(title: string): string {
  const plain = title
    .normalize("NFKD")
    .replace(/[^\x00-\x7f]/g, "")
    .toLowerCase();
  const words = plain.match(/[a-z0-9]+/g) ?? [];
  let slug = "";
  for (const word of words) {
    const longer = slug ? `${slug}-${word}` : word;
    if (longer.length > 100) break;
    slug = longer;
  }
  return slug || (words[0]?.slice(0, 100) ?? "");
}

export const tone = (status: Status): Tone => MARK[status]?.tone ?? "neutral";

/**
 * Studio drafts that wait for this person's review: briefs in review, and main content and
 * channel versions whose checks passed. Home's "Waiting for you" and the Approvals page show
 * them, so an approver does not have to find them in the Studio.
 *
 * The same rule as the API's (mos.creative.own_work, CLAUDE.md rule 12, ADR-030): the person
 * may approve content and neither wrote the version nor sent it on, or the API says they are
 * the only one who may approve it (`you_may_self_approve`). A version the QA team is still
 * reviewing, or that did not pass, waits for its writer or the AI, not for a person
 * (`checks_passed`, the API's own `qa.passed`).
 */
import { placement } from "./calendar";
import { can, type Rights } from "./roles";

/** The most of each kind the pages read; the API's own limit is 200. */
export const STUDIO_WAITING_LIMIT = 100;

interface Waiting {
  id: string;
  status: string;
  checks_passed: boolean;
  you_may_self_approve: boolean;
  submitted_by_id: string | null;
}

export interface StudioLists {
  briefs: readonly (Waiting & { topic: string; created_by_id: string | null })[] | null;
  masters: readonly (Waiting & { headline: string; concept: string; author_user_id: string | null })[] | null;
  adaptations: readonly (Waiting & { channel: string; format: string; author_user_id: string | null })[] | null;
}

export interface StudioWaitingItem {
  kind: "brief" | "master" | "adaptation";
  id: string;
  /** "Brief", "Main content" or "Channel version". */
  label: string;
  title: string;
  href: string;
}

const KIND_LABEL: Record<StudioWaitingItem["kind"], string> = {
  brief: "Brief",
  master: "Main content",
  adaptation: "Channel version",
};

/** "Brief: Monsoon hills — waiting for your review". */
export function studioWaitingLine(item: StudioWaitingItem): string {
  return `${item.label}: ${item.title} — waiting for your review`;
}

/**
 * What waits for this person, briefs first; null when none of the lists could be read.
 * `me` is the person's user id and `rights` their rights in the organization (lib/roles.ts).
 */
export function studioWaiting(lists: StudioLists, me: string, rights: Rights, base: string): StudioWaitingItem[] | null {
  if (lists.briefs === null && lists.masters === null && lists.adaptations === null) return null;
  const approver = can(rights, "content.approve");
  const mayDecide = (row: Waiting, waiting: string, wrote: string | null) =>
    row.status === waiting &&
    row.checks_passed &&
    ((approver && wrote !== me && row.submitted_by_id !== me) || row.you_may_self_approve);
  const item = (kind: StudioWaitingItem["kind"], id: string, title: string, segment: string): StudioWaitingItem => ({
    kind,
    id,
    label: KIND_LABEL[kind],
    title,
    href: `${base}/studio/${segment}/${id}`,
  });
  return [
    ...(lists.briefs ?? [])
      .filter((b) => mayDecide(b, "in_review", b.created_by_id))
      .map((b) => item("brief", b.id, b.topic, "briefs")),
    ...(lists.masters ?? [])
      .filter((m) => mayDecide(m, "in_qa", m.author_user_id))
      .map((m) => item("master", m.id, m.headline || m.concept, "content")),
    ...(lists.adaptations ?? [])
      .filter((a) => mayDecide(a, "in_qa", a.author_user_id))
      .map((a) => item("adaptation", a.id, placement(a), "adaptations")),
  ];
}

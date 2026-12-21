"use server";

import { randomUUID } from "node:crypto";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import type { components } from "@mos/api-client";

import { copyOf } from "@/lib/adaptation";
import { api } from "@/lib/api";
import { selfApproveTicked } from "@/lib/approvals";
import { type FormState, lines, optional, problemState, text } from "@/lib/form";
import { withOffset } from "@/lib/publishing";
import { plainFieldNames } from "@/lib/studio";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/studio`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

// Fields left out of a new brief come from the calendar entry or the version it is based
// on; the generated type marks defaulted fields as required.
type NewBrief = components["schemas"]["BriefIn"];

/** The editable fields a brief form sends; claims are ticked boxes named claim_ids. */
function briefFields(form: FormData) {
  return {
    key_messages: lines(form, "key_messages"),
    claim_ids: form.getAll("claim_ids").map(String),
    cta: optional(form, "cta"),
    due_on: optional(form, "due_on"),
    notes: optional(form, "notes"),
  };
}

export async function startBrief(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const entry = text(form, "calendar_entry_id");
  if (!entry) return { error: "Choose a calendar entry." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", {
    params: { path: path(org, brand) },
    body: { calendar_entry_id: entry, ...briefFields(form) } as NewBrief,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/briefs/${result.data.id}`);
}

export async function newBriefVersion(org: string, brand: string, entry: string, basedOn: string): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", {
    params: { path: path(org, brand) },
    body: { calendar_entry_id: entry, based_on_id: basedOn } as NewBrief,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand));
  redirect(`${root(org, brand)}/briefs/${result.data.id}`);
}

export async function editBrief(
  org: string,
  brand: string,
  brief: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.PATCH("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}", {
    params: { path: { ...path(org, brand), brief_id: brief } },
    body: { topic: text(form, "topic"), ...briefFields(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Brief saved." };
}

export async function moveBrief(
  org: string,
  brand: string,
  brief: string,
  status: "draft" | "in_review" | "approved" | "rejected",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs/{brief_id}/status", {
    params: { path: { ...path(org, brand), brief_id: brief } },
    body: { status, note: optional(form, "note"), self_approve: status === "approved" && selfApproveTicked(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  const done = { draft: "Back to draft.", in_review: "Sent for review.", approved: "Approved.", rejected: "Rejected." };
  return { ok: done[status] };
}

// Fields left out of master content (claims, call to action) come from the brief.
type NewMaster = components["schemas"]["MasterContentIn"];

export async function writeMaster(
  org: string,
  brand: string,
  brief: string,
  basedOn: string | null,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content", {
    params: { path: path(org, brand) },
    body: {
      brief_id: brief,
      based_on_id: basedOn,
      concept: text(form, "concept"),
      headline: text(form, "headline"),
      core_message: text(form, "core_message"),
      body: text(form, "body"),
      claim_ids: form.getAll("claim_ids").map(String),
      cta: optional(form, "cta"),
    } as NewMaster,
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  redirect(`${root(org, brand)}/content/${result.data.id}`);
}

export async function askCopywriter(org: string, brand: string, brief: string): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/content-productions", {
    params: { path: path(org, brand) },
    body: { brief_id: brief },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "The AI copywriter is writing. Its version appears here once it passes the checks." };
}

type Move = "draft" | "in_qa" | "approved" | "rejected";
const MOVED: Record<Move, string> = {
  draft: "Back to draft.",
  in_qa: "Sent for checking. The results show below.",
  approved: "Approved.",
  rejected: "Rejected.",
};

export async function moveMaster(
  org: string,
  brand: string,
  master: string,
  status: Move,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content/{master_id}/status", {
    params: { path: { ...path(org, brand), master_id: master } },
    body: { status, note: optional(form, "note"), self_approve: status === "approved" && selfApproveTicked(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: MOVED[status] };
}

type NewAdaptation = components["schemas"]["AdaptationIn"];

export async function writeAdaptation(
  org: string,
  brand: string,
  master: string,
  basedOn: string | null,
  channel: string,
  format: string,
  fields: string[],
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations", {
    params: { path: path(org, brand) },
    body: {
      master_content_id: master,
      based_on_id: basedOn,
      channel,
      format,
      mode: text(form, "mode"),
      copy: copyOf(fields, (f) => String(form.get(`copy.${f}`) ?? "")),
      asset_version_ids: form.getAll("asset_version_ids").map(String),
    } as NewAdaptation,
  });
  if (result.error) return problemState(plainFieldNames(result.error));
  revalidatePath(root(org, brand), "layout");
  redirect(`${root(org, brand)}/adaptations/${result.data.id}`);
}

export async function moveAdaptation(
  org: string,
  brand: string,
  adaptation: string,
  status: Move,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/status", {
    params: { path: { ...path(org, brand), adaptation_id: adaptation } },
    body: { status, note: optional(form, "note"), self_approve: status === "approved" && selfApproveTicked(form) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: MOVED[status] };
}

// Publishing (backlog 5.4.7). Times are typed as the brand's wall clock and sent with the
// zone's offset; an empty time means the calendar entry's time.

const publications = (org: string, brand: string) => `${root(org, brand)}/publishing`;

function revalidatePublishing(org: string, brand: string, adaptation: string) {
  revalidatePath(`${root(org, brand)}/adaptations/${adaptation}`);
  revalidatePath(publications(org, brand));
}

export async function schedulePublication(
  org: string,
  brand: string,
  adaptation: string,
  timeZone: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const local = text(form, "scheduled_local");
  const when = local ? withOffset(local, timeZone) : null;
  if (local && !when) return { error: "Choose a date and time." };
  const account = text(form, "integration_account_id");
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
    params: { path: path(org, brand) },
    body: {
      adaptation_id: adaptation,
      integration_account_id: account || null,
      scheduled_at: when,
      idempotency_key: `pub-${randomUUID()}`,
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePublishing(org, brand, adaptation);
  const done = result.data;
  if (done.status === "awaiting_approval") return { ok: "Scheduled. It goes out once someone approves it." };
  if (done.mode === "assisted") return { ok: "Added to the posts a person makes by hand." };
  return { ok: "Scheduled." };
}

export async function reschedulePublication(
  org: string,
  brand: string,
  adaptation: string,
  publication: string,
  timeZone: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const when = withOffset(text(form, "scheduled_local"), timeZone);
  if (!when) return { error: "Choose a date and time." };
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/reschedule",
    { params: { path: { ...path(org, brand), publication_id: publication } }, body: { scheduled_at: when } },
  );
  if (result.error) return problemState(result.error);
  revalidatePublishing(org, brand, adaptation);
  return { ok: "New time saved." };
}

export async function cancelPublication(
  org: string,
  brand: string,
  adaptation: string,
  publication: string,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/cancel", {
    params: { path: { ...path(org, brand), publication_id: publication } },
  });
  if (result.error) return problemState(result.error);
  revalidatePublishing(org, brand, adaptation);
  return { ok: "Cancelled." };
}

export async function markPosted(
  org: string,
  brand: string,
  adaptation: string,
  publication: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/posted", {
    params: { path: { ...path(org, brand), publication_id: publication } },
    body: { url: text(form, "url") },
  });
  if (result.error) return problemState(result.error);
  revalidatePublishing(org, brand, adaptation);
  return { ok: "Marked as posted." };
}

/** Ask to delete a published post, or update its text to the newer approved version
 * (backlog 5.3.3). It goes through the Action Gateway as this person. */
export async function changePost(
  org: string,
  brand: string,
  adaptation: string,
  publication: string,
  kind: "edit" | "delete",
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/changes", {
    params: { path: { ...path(org, brand), publication_id: publication } },
    body: { kind, idempotency_key: `change-${randomUUID()}` },
  });
  if (result.error) return problemState(result.error);
  revalidatePublishing(org, brand, adaptation);
  return { ok: "Asked. The app's safety checks look at it now; this page shows when the platform confirms it." };
}

// Notes on a draft (backlog R.1.2): comments and suggested changes on the main version or a
// channel version. Putting suggestions in saves a new version and opens it.

type NoteSubject = "master_content" | "channel_adaptation";
const versionPage = (org: string, brand: string, subject: NoteSubject, id: string) =>
  `${root(org, brand)}/${subject === "master_content" ? "content" : "adaptations"}/${id}`;

export async function addDraftNote(
  org: string,
  brand: string,
  subject: NoteSubject,
  version: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const kind = text(form, "kind") === "comment" ? "comment" : "suggestion";
  // Kept exactly as written: the words must match the draft, spaces included.
  const quote = String(form.get("quote") ?? "");
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/draft-notes", {
    params: { path: path(org, brand) },
    body: {
      subject_type: subject,
      subject_id: version,
      field: text(form, "field"),
      kind,
      quote: quote.trim() ? quote : null,
      replacement: kind === "suggestion" ? String(form.get("replacement") ?? "") : null,
      body: optional(form, "body"),
    },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(versionPage(org, brand, subject, version));
  return { ok: kind === "suggestion" ? "Suggestion added." : "Comment added." };
}

export async function applyDraftNotes(
  org: string,
  brand: string,
  subject: NoteSubject,
  version: string,
  notes: string[],
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/draft-notes/apply", {
    params: { path: path(org, brand) },
    body: { subject_type: subject, subject_id: version, note_ids: notes },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  redirect(versionPage(org, brand, subject, result.data.subject_id));
}

/** Ask the AI writer to handle the open notes on a draft: it changes the text or answers. */
export async function askAiForNotes(org: string, brand: string, subject: NoteSubject, version: string): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/draft-notes/runs", {
    params: { path: path(org, brand) },
    body: { subject_type: subject, subject_id: version },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(versionPage(org, brand, subject, version));
  return { ok: "The AI writer has started on the notes." };
}

export async function answerDraftNote(
  org: string,
  brand: string,
  subject: NoteSubject,
  version: string,
  note: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/draft-notes/{note_id}/reply", {
    params: { path: { ...path(org, brand), note_id: note } },
    body: { reply: text(form, "reply") },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(versionPage(org, brand, subject, version));
  return { ok: "Answer sent." };
}

export async function settleDraftNote(
  org: string,
  brand: string,
  subject: NoteSubject,
  version: string,
  note: string,
  status: "dismissed" | "open",
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/draft-notes/{note_id}/status", {
    params: { path: { ...path(org, brand), note_id: note } },
    body: { status },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(versionPage(org, brand, subject, version));
  return { ok: status === "dismissed" ? "Set aside." : "Open again." };
}

/**
 * A version of approved content in another language, or for a market (its prices in the
 * market's currency). Each field of the original is written again; list fields one item per
 * line. The API checks it as written (backlog H.6.2, L.3).
 */
export async function writeTranslation(
  org: string,
  brand: string,
  adaptation: string,
  fields: string[],
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const choice = text(form, "target");
  const [language = "", market = ""] = choice.split("|");
  if (!language) return { error: "Choose the language, or the market, of the version." };
  const copy = copyOf(fields, (field) => String(form.get(`copy_${field}`) ?? ""));
  if (!Object.keys(copy).length) return { error: "Write the version's text." };
  const client = await api(`${root(org, brand)}/adaptations/${adaptation}`);
  const made = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/translations", {
    params: { path: { ...path(org, brand), adaptation_id: adaptation } },
    body: { language: language as components["schemas"]["TranslationIn"]["language"], market_id: market || null, copy },
  });
  if (made.error) return problemState(made.error);
  revalidatePath(`${root(org, brand)}/adaptations/${adaptation}`);
  return made.data.checks.passed
    ? { ok: "Version saved. Someone else approves it." }
    : { error: "Saved, but some checks did not pass. Fix what they found and save again." };
}

/** Ask the AI translator for a first draft of a version (backlog L.4). */
export async function askTranslationDraft(
  org: string,
  brand: string,
  adaptation: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const [language = "", market = ""] = text(form, "target").split("|");
  if (!language) return { error: "Choose the language, or the market, of the version." };
  const client = await api(`${root(org, brand)}/adaptations/${adaptation}`);
  const asked = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/translation-drafts", {
    params: { path: { ...path(org, brand), adaptation_id: adaptation } },
    body: { language: language as components["schemas"]["DraftAskIn"]["language"], market_id: market || null },
  });
  if (asked.error) return problemState(asked.error);
  revalidatePath(`${root(org, brand)}/adaptations/${adaptation}`);
  return { ok: "The AI is writing a draft. It appears here in a minute, checked, for someone to approve." };
}

/** Approve a version (every check passed) or send it back with why. */
export async function decideTranslation(
  org: string,
  brand: string,
  adaptation: string,
  translation: string,
  decision: "approve" | "reject",
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const note = optional(form, "note");
  if (decision === "reject" && !note) return { error: "Say what to change." };
  const client = await api(`${root(org, brand)}/adaptations/${adaptation}`);
  const done = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/translations/{translation_id}/decision", {
    params: { path: { ...path(org, brand), translation_id: translation } },
    body: { decision, note },
  });
  if (done.error) return problemState(done.error);
  revalidatePath(`${root(org, brand)}/adaptations/${adaptation}`);
  return { ok: decision === "approve" ? "Approved." : "Sent back." };
}

/** A person asks the QA team (the Brand Guardian and the content critic) to review a draft. */
export async function askQaTeam(org: string, brand: string, subject: NoteSubject, version: string): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/qa-team/runs", {
    params: { path: path(org, brand) },
    body: { subject_type: subject, subject_id: version },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(versionPage(org, brand, subject, version));
  return { ok: "Your QA team is reviewing it." };
}

/**
 * Turns what an AI review found into notes on the draft; with `ai`, the AI writer then
 * makes the changes in a new version, which the QA team reviews again.
 */
export async function fixQaFindings(
  org: string,
  brand: string,
  subject: NoteSubject,
  version: string,
  review: string,
  ai: boolean,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/qa-reviews/{review_id}/fixes", {
    params: { path: { ...path(org, brand), review_id: review } },
    body: { ai },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(versionPage(org, brand, subject, version));
  if (ai) return { ok: "The AI writer is making the fixes. Your QA team reviews the new version next." };
  const added = result.data.note_ids.length;
  return { ok: added ? `${added} ${added === 1 ? "note" : "notes"} added.` : "These are already in the notes." };
}

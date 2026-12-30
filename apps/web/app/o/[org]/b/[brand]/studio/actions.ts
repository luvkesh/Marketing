"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import type { components } from "@mos/api-client";

import { copyOf } from "@/lib/adaptation";
import { api } from "@/lib/api";
import { selfApproveTicked } from "@/lib/approvals";
import { entryFields } from "@/lib/calendar";
import { type FormState, lines, optional, problemState, text } from "@/lib/form";
import { ALREADY_SENT, STALE_PAGE, keyFor, replayed, sentProblem } from "@/lib/idempotency";
import { gapNote, withOffset } from "@/lib/publishing";
import { ASPECT_RATIOS, VIDEO_RATIOS, VIDEO_SECONDS, type VideoJob, videoEndedWords } from "@/lib/assets";
import {
  allLinks,
  type BoxState,
  earlyFields,
  inspirationCount,
  isMake,
  MAX_INSPIRATIONS,
  MAX_REFERENCES,
  maxWordsFor,
  parseSent,
  type Sent,
  startPicture,
  titleOf,
  topicOf,
  wellFormed,
  wordsLimitProblem,
} from "@/lib/create-box";
import { goalKpi, isBareLink, isSource, repeatsInspiration } from "@/lib/inspirations";
import { FAILED_NOTE } from "@/lib/qa-words";
import { plainFieldNames } from "@/lib/studio";

const root = (org: string, brand: string) => `/o/${org}/b/${brand}/studio`;
const path = (org: string, brand: string) => ({ org_id: org, brand_id: brand });

/**
 * A refusal of a decision in words for the form it came from: a note left out says what that
 * form's own field asks for ("What to change" on Back to draft, "Why" on Reject).
 */
function moveProblem(status: string, error: unknown): FormState {
  const code = error && typeof error === "object" ? (error as { code?: unknown }).code : undefined;
  if (code === "note_required" && status === "draft") return { error: "Say what to change: it is someone else's version." };
  if (code === "note_required" && status === "rejected") return { error: "Say why you reject it." };
  if (code === "creator_cannot_approve") return { error: "You wrote or sent this version, so someone else on your team decides on it." };
  return problemState(error);
}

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

/** Only the fields a new brief's form filled in: one left empty (or not on the form, like
 * the due day and notes) is left out, so the API takes it from the calendar entry: due on
 * its planned day, with its notes (r1-N3). */
function givenFields<T extends Record<string, unknown>>(fields: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(fields).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && v.length === 0)),
  ) as Partial<T>;
}

export async function startBrief(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const entry = text(form, "calendar_entry_id");
  if (!entry) return { error: "Choose a calendar entry." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", {
    params: { path: path(org, brand) },
    body: {
      calendar_entry_id: entry,
      ...givenFields(briefFields(form)),
      inspiration_ids: form.getAll("inspiration_ids").map(String),
    } as NewBrief,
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
  if (result.error) return moveProblem(status, result.error);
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
  if (result.error) return moveProblem(status, result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: MOVED[status] };
}


/**
 * "Edit as a new version" on a main version that did not pass its checks. A new version can
 * only start from a draft (the API answers `content_in_progress` for one still in QA), so the
 * failed version goes back to draft first, then the editor opens on it.
 */
export async function reviseFailedMaster(org: string, brand: string, master: string, brief: string): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/master-content/{master_id}/status", {
    params: { path: { ...path(org, brand), master_id: master } },
    body: { status: "draft", note: FAILED_NOTE, self_approve: false },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  redirect(`${root(org, brand)}/briefs/${brief}/write?from=${master}`);
}

/** The same for a channel version that did not pass its checks. */
export async function reviseFailedAdaptation(
  org: string,
  brand: string,
  adaptation: string,
  master: string,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}/status", {
    params: { path: { ...path(org, brand), adaptation_id: adaptation } },
    body: { status: "draft", note: FAILED_NOTE, self_approve: false },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  redirect(`${root(org, brand)}/content/${master}/adapt?from=${adaptation}`);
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
  if (result.error) return moveProblem(status, result.error);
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
  pageKey: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const local = text(form, "scheduled_local");
  const when = local ? withOffset(local, timeZone) : null;
  if (local && !when) return { error: "Choose a date and time." };
  // Made when the page was shown, so pressing again schedules it once.
  const key = keyFor("pub", pageKey);
  if (!key) return STALE_PAGE;
  const account = text(form, "integration_account_id");
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
    params: { path: path(org, brand) },
    body: {
      adaptation_id: adaptation,
      integration_account_id: account || null,
      scheduled_at: when,
      idempotency_key: key,
    },
  });
  if (result.error) return sentProblem(result.error);
  revalidatePublishing(org, brand, adaptation);
  if (replayed(result)) return { ok: ALREADY_SENT };
  const done = result.data;
  const moved = local ? gapNote(local, timeZone) : "";
  if (done.status === "awaiting_approval") return { ok: `Scheduled. It goes out once someone approves it.${moved}` };
  if (done.mode === "assisted") return { ok: `Added to the posts a person makes by hand.${moved}` };
  return { ok: `Scheduled.${moved}` };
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
  const local = text(form, "scheduled_local");
  const when = withOffset(local, timeZone);
  if (!when) return { error: "Choose a date and time." };
  const client = await api(root(org, brand));
  const result = await client.POST(
    "/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/reschedule",
    { params: { path: { ...path(org, brand), publication_id: publication } }, body: { scheduled_at: when } },
  );
  if (result.error) return problemState(result.error);
  revalidatePublishing(org, brand, adaptation);
  return { ok: `New time saved.${gapNote(local, timeZone)}` };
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
  pageKey: string,
): Promise<FormState> {
  // Made when the page was shown, so pressing again asks once.
  const key = keyFor("change", pageKey);
  if (!key) return STALE_PAGE;
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/publications/{publication_id}/changes", {
    params: { path: { ...path(org, brand), publication_id: publication } },
    body: { kind, idempotency_key: key },
  });
  if (result.error) return sentProblem(result.error);
  revalidatePublishing(org, brand, adaptation);
  if (replayed(result)) return { ok: ALREADY_SENT };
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

/** Your AI team makes the post for a calendar entry: code drafts the brief (covering the
 * inspirations ticked) and sends it for review; each approval starts the next writer. */
export async function startAutoPost(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const entry = text(form, "calendar_entry_id");
  if (!entry) return { error: "Choose the post from your calendar." };
  const chosen = form.getAll("inspiration_ids").map(String);
  if (chosen.length > 5) return { error: "Pick up to five inspirations." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts", {
    params: { path: path(org, brand) },
    body: { calendar_entry_id: entry, inspiration_ids: chosen, say: optional(form, "say"), ahead: false },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Your AI team drafted the brief and sent it for approval. Once it is approved, it writes the post." };
}

/** The next step of a post the AI team makes, with the pictures ticked for the channel post. */
export async function proceedAutoPost(
  org: string,
  brand: string,
  post: string,
  _prev: FormState,
  form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts/{auto_post_id}/proceed", {
    params: { path: { ...path(org, brand), auto_post_id: post } },
    body: { asset_version_ids: form.getAll("asset_version_ids").map(String) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Your AI team is on it." };
}

/** A link or a note to take after. */
export async function addInspiration(org: string, brand: string, _prev: FormState, form: FormData): Promise<FormState> {
  const source = text(form, "source");
  if (!isSource(source)) return { error: "Say what kind of inspiration it is." };
  const url = optional(form, "url");
  const title = text(form, "title");
  // Spaces only are no idea; the field is "Your idea", not the API's "title".
  if (!title) return { error: "Write your idea in a few words." };
  // The idea is said in words: a link on its own names nothing a post can be about.
  if (isBareLink(title)) return { error: "Say the idea in a few words, and put the link in the Link field." };
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", {
    params: { path: path(org, brand) },
    body: { kind: url ? "link" : "note", source, title, note: optional(form, "note"), url },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Added. Tick it when you ask your AI team for a post." };
}

/** A picture already uploaded to the media library becomes an inspiration. */
export async function addPictureInspiration(
  org: string,
  brand: string,
  file: { assetId: string; title: string; source: string; note: string | null },
): Promise<string | null> {
  if (!isSource(file.source)) return "Say what kind of inspiration it is.";
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", {
    params: { path: path(org, brand) },
    body: { kind: "picture", source: file.source, title: file.title, note: file.note, asset_id: file.assetId },
  });
  if (result.error) return problemState(result.error).error ?? "Could not add the picture.";
  revalidatePath(root(org, brand), "layout");
  return null;
}

/** Something the app caught, kept as an inspiration (once). */
export async function keepCaught(
  org: string,
  brand: string,
  ref: string,
  title: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", {
    params: { path: path(org, brand) },
    body: { kind: "note", source: "caught", title: title.slice(0, 200), caught_ref: ref },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Kept as an inspiration." };
}

export async function askTrendScout(org: string, brand: string, _prev: FormState, _form: FormData): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/trend-scouts", {
    params: { path: path(org, brand) },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Your AI team is looking at what is coming up. It takes a minute." };
}

export async function removeInspiration(
  org: string,
  brand: string,
  id: string,
  _prev: FormState,
  _form: FormData,
): Promise<FormState> {
  const client = await api(root(org, brand));
  const result = await client.DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations/{inspiration_id}", {
    params: { path: { ...path(org, brand), inspiration_id: id } },
  });
  if (result.error) return problemState(result.error);
  revalidatePath(root(org, brand), "layout");
  return { ok: "Removed." };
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

/**
 * Waits a few seconds for the provider's job to start: when it ended instead (refused, not
 * available, over budget), why; null once it runs or is still waiting its turn.
 */
async function videoStartEnded(
  client: Awaited<ReturnType<typeof api>>,
  org: string,
  brand: string,
  job: VideoJob,
): Promise<string | null> {
  let now: VideoJob = job;
  for (let i = 0; i < 8 && now.status === "queued"; i++) {
    await new Promise((r) => setTimeout(r, 500));
    const got = await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-jobs/{job_id}", {
      params: { path: { ...path(org, brand), job_id: job.id } },
    });
    if (!got.data) return null;
    now = got.data;
  }
  return now.status === "queued" || now.status === "running" || now.status === "succeeded" ? null : videoEndedWords(now);
}

/**
 * The Studio's one creation box: a post, a picture or a video from the words, the links and
 * the files (already uploaded and checked) a person gave. Pictures follow the pictures given;
 * a video starts from the first picture; a post covers the words, the links and the pictures
 * as inspirations, and goes on the calendar for the day chosen.
 */
export async function makeFromBox(org: string, brand: string, _prev: FormState, form: FormData): Promise<BoxState> {
  const make = text(form, "make");
  if (!isMake(make)) return { error: "Choose what to make." };
  // A lone half of an emoji (pasted from somewhere) would be refused by the API: it is no character.
  const words = wellFormed(text(form, "words"));
  if (!words) return { error: "Say what you want made." };
  // The whole text is sent, never cut: more than the API keeps is refused, with the limit named.
  if (words.length > maxWordsFor(make)) return { error: wordsLimitProblem(make, words.length) };
  const files = form
    .getAll("files")
    .map(String)
    .map(parseSent)
    .filter((f): f is Sent => f !== null);
  const links = allLinks(form.getAll("links").map(String), words);
  const pictures = files.filter((f) => f.kind === "picture");
  const model = optional(form, "model") ?? undefined;
  const client = await api(root(org, brand));
  const title = titleOf(words, make === "video" ? "A video from the Studio" : "A picture from the Studio");

  if (make === "picture") {
    if (pictures.length > MAX_REFERENCES)
      return {
        error: `A picture can follow up to ${MAX_REFERENCES} of your pictures.`,
      };
    const ratio = text(form, "aspect_ratio") || "1:1";
    if (!(ASPECT_RATIOS as readonly string[]).includes(ratio)) return { error: "Choose a shape." };
    const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/generations", {
      params: { path: path(org, brand) },
      body: {
        title,
        prompt: words,
        aspect_ratio: ratio as (typeof ASPECT_RATIOS)[number],
        seed: 0,
        // A JPEG, the one file type every channel's posts take (an Instagram post takes JPEG
        // only), so a picture made here can go in any post.
        output_format: "jpeg",
        model,
        reference_version_ids: pictures.map((p) => p.versionId),
      },
    });
    if (result.error) return problemState(result.error);
    revalidatePath(`/o/${org}/b/${brand}`, "layout");
    return {
      made: { href: `/o/${org}/b/${brand}/assets/${result.data.asset.id}`, label: "See the picture" },
      ok: result.data.reused
        ? `Already made from the same words: "${result.data.asset.title}" is in your media library, at no cost.`
        : `Made "${result.data.asset.title}". It is in your media library once its checks finish.`,
    };
  }

  if (make === "video") {
    const ratio = text(form, "aspect_ratio") || "9:16";
    const seconds = Number.parseInt(text(form, "seconds") || "5", 10);
    if (!(VIDEO_RATIOS as readonly string[]).includes(ratio)) return { error: "Choose a shape." };
    if (!(VIDEO_SECONDS as readonly number[]).includes(seconds)) return { error: "A video is 5 or 9 seconds." };
    const start = startPicture(files);
    const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/videos", {
      params: { path: path(org, brand) },
      body: {
        title,
        prompt: words,
        aspect_ratio: ratio as (typeof VIDEO_RATIOS)[number],
        seconds: seconds as (typeof VIDEO_SECONDS)[number],
        // The model picked sets the size; 720p when none is picked.
        resolution: "720p",
        loop: false,
        model,
        start_version_id: start?.versionId,
      },
    });
    if (result.error) return problemState(result.error);
    revalidatePath(`/o/${org}/b/${brand}`, "layout");
    const made = { href: `/o/${org}/b/${brand}/assets/${result.data.asset.id}`, label: "See the video" };
    if (result.data.version)
      return {
        made,
        ok: `Already made from the same words: "${result.data.asset.title}" is in your media library, at no cost.`,
      };
    // The provider's job starts a moment later: one that could not start is said, not "Started".
    const ended = result.data.job ? await videoStartEnded(client, org, brand, result.data.job) : null;
    if (ended) return { error: ended };
    return {
      made,
      ok: result.data.reused
        ? `"${result.data.asset.title}" is already being made from the same words.`
        : `Started "${result.data.asset.title}". A video takes a few minutes; it shows in your media library once it is made and checked.`,
    };
  }

  // A post: the words, each link and each picture become inspirations it must cover.
  const covered = form.getAll("inspiration_ids").map(String).slice(0, 1);
  if (inspirationCount(words, links.length, pictures.length) + covered.length > MAX_INSPIRATIONS) {
    return {
      error: `A post covers up to ${MAX_INSPIRATIONS} things: your words plus up to ${MAX_INSPIRATIONS - 1} links and pictures.`,
    };
  }
  const fields = entryFields(form);
  if (!fields.channel || !fields.format) return { error: "Choose where the post goes." };
  if (!text(form, "date")) return { error: "Choose the day it goes out." };
  if (!fields.objective_id) return { error: "Choose the goal it is for." };
  const topic = topicOf(words);
  const chosen: string[] = [...covered];
  // The inspirations made here are taken back if the post cannot be put on the calendar, so a
  // try that did not work leaves nothing behind (a new try makes them again).
  const made: string[] = [];
  const undo = async (error: unknown): Promise<FormState> => {
    for (const id of made) {
      await client
        .DELETE("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations/{inspiration_id}", {
          params: { path: { ...path(org, brand), inspiration_id: id } },
        })
        .catch(() => undefined);
    }
    return problemState(error);
  };
  const [goals, from] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/objectives", { params: { path: path(org, brand) } })
      .then((r) => r.data ?? []),
    covered[0]
      ? client
          .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", { params: { path: path(org, brand) } })
          .then((r) => (r.data ?? []).find((i) => i.id === covered[0]))
      : undefined,
  ]);
  // The words are kept as an inspiration only when they say more than the post's topic (its
  // first sentence, which the brief already carries) and are not the covered inspiration's
  // own words: a post made from an inspiration covers it once (t3-6).
  const saysMore = words.replace(/https?:\/\/\S+/g, " ").replace(/\s+/g, " ").trim() !== topic;
  if (saysMore && !repeatsInspiration(words, from)) {
    const asked = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", {
      params: { path: path(org, brand) },
      body: {
        kind: "note",
        source: "own",
        title: titleOf(words, "What you asked for").slice(0, 200),
        note: words.slice(0, 1000),
      },
    });
    if (asked.error) return problemState(asked.error);
    chosen.push(asked.data.id);
    made.push(asked.data.id);
  }
  for (const url of links) {
    const r = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", {
      params: { path: path(org, brand) },
      body: {
        kind: "link",
        source: "own",
        title: `Link: ${url.replace(/^https?:\/\/(www\.)?/, "")}`.slice(0, 200),
        url,
      },
    });
    if (r.error) return undo(r.error);
    chosen.push(r.data.id);
    made.push(r.data.id);
  }
  for (const [n, p] of pictures.entries()) {
    const r = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/inspirations", {
      params: { path: path(org, brand) },
      body: {
        kind: "picture",
        source: "own",
        title: pictures.length > 1 ? `Your picture ${n + 1}` : "Your picture",
        asset_id: p.assetId,
      },
    });
    if (r.error) return undo(r.error);
    chosen.push(r.data.id);
    made.push(r.data.id);
  }
  const planned = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
    params: { path: path(org, brand) },
    body: {
      topic,
      objective_id: fields.objective_id,
      // The goal's own number, the way the calendar names it (not one number for every post).
      kpi_key: goalKpi(goals.find((g) => g.id === fields.objective_id)),
      channel: fields.channel,
      format: fields.format,
      planned_local: fields.planned_local,
      status: "planned",
    },
  });
  if (planned.error) return undo(planned.error);
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts", {
    params: { path: path(org, brand) },
    body: { calendar_entry_id: planned.data.id, inspiration_ids: chosen, ahead: false },
  });
  revalidatePath(`/o/${org}/b/${brand}`, "layout");
  if (result.error) {
    const why = problemState(result.error).error ?? "Try again.";
    return {
      error: `The post is on your calendar now, but your AI team could not start on it. ${why} Open the Studio again and pick it under "Which post".`,
    };
  }
  return {
    ok: "It is on your calendar, and your AI team drafted the brief and sent it for approval. Once it is approved, it writes the post.",
  };
}

/**
 * The creation box pressed before the page's scripts were ready: the browser posts the form by
 * itself (no files can be in it yet), and this does the same as the page's own submit. On a
 * problem the words come back, so nothing typed is lost when the page is shown again.
 */
export async function makeFromBoxEarly(org: string, brand: string, _prev: BoxState, form: FormData): Promise<BoxState> {
  const fields = earlyFields(form);
  const result = await makeFromBox(org, brand, {}, fields);
  // The box stays on what was made ("A picture"), also when it worked.
  if (result.ok) return { ...result, make: text(fields, "make") };
  return { ...result, words: text(fields, "words"), make: text(fields, "make") };
}

/** A file put in the creation box is the brand's own to post: its licence says so. */
export async function markOwned(org: string, brand: string, assetId: string): Promise<string | null> {
  const client = await api(root(org, brand));
  const result = await client.POST("/api/v1/orgs/{org_id}/brands/{brand_id}/assets/{asset_id}/licences", {
    params: { path: { ...path(org, brand), asset_id: assetId } },
    body: {
      basis: "owned",
      scope: "Added in the Studio by a member who said it is the business's own.",
    },
  });
  return result.error ? (problemState(result.error).error ?? "Could not record that it is yours.") : null;
}

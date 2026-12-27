"use client";

import { Button, Field, InlineAlert, Input, Select } from "@mos/ui";
import { useRouter } from "next/navigation";
import { useActionState, useState } from "react";

import { IMAGE_TYPES, IN_PROGRESS, type ImageType, imageType, UPLOAD_UNREACHABLE } from "@/lib/assets";
import { ownFields } from "@/lib/form-fields";
import { pressedEarly } from "@/lib/pressed-early";
import { useHydrated } from "@/lib/use-hydrated";

type Step = "idle" | "uploading" | "checking";

interface Actions {
  start: (file: {
    title: string;
    kind: "image" | "logo";
    filename: string;
    contentType: ImageType;
    size: number;
    tags: string[];
  }) => Promise<
    | { ok: true; assetId: string; versionId: string; url: string; fields: Record<string, string> }
    | { ok: false; error: string }
  >;
  complete: (versionId: string) => Promise<string | null>;
  status: (versionId: string) => Promise<string>;
  /** Why the checks refused the file, in words. */
  refusal: (versionId: string) => Promise<string | null>;
  /** The file never reached storage: the empty version (and new asset) is taken back. */
  cancel: (versionId: string) => Promise<void>;
  refresh: () => Promise<void>;
  /** Records that the file is the business's own (its right to use it), when ticked. */
  own?: (assetId: string) => Promise<string | null>;
}

const RESULT: Record<string, string> = {
  stored: "Uploaded and checked.",
  duplicate: "The brand already has this exact file; the existing one is kept and nothing new was added.",
  rejected: "The file was refused by the checks, so it was not added.",
  quarantined: "Malware was found; the file was deleted.",
  failed: "The checks could not run. Try again later.",
};

/**
 * Uploads an image straight to object storage with the presigned POST from the API, asks
 * the API to check it (type, malware, hash, size, near-duplicates) and waits for the result.
 * Without ``newAsset`` it uploads the next version of an existing asset.
 */
export function AssetUpload({ actions, maxBytes, newAsset = true }: { actions: Actions; maxBytes: number; newAsset?: boolean }) {
  const router = useRouter();
  const [step, setStep] = useState<Step>("idle");
  const hydrated = useHydrated();
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [ownNote, setOwnNote] = useState<string | null>(null);
  // A press before the page is ready posts to the server (nothing lands in the address) and
  // says so; the button waits for the page (hydrated), so it rarely comes to that.
  const [early, earlyAction] = useActionState(pressedEarly, null);

  async function submit(form: HTMLFormElement) {
    const data = ownFields(new FormData(form));
    const file = data.get("file");
    // A new try replaces the last one's result, whatever happens next.
    setResult(null);
    setReason(null);
    setOwnNote(null);
    if (!(file instanceof File) || file.size === 0) return setError("Choose an image.");
    const type = imageType(file);
    if (!type) return setError("Use a PNG, JPEG or WebP image.");
    if (file.size > maxBytes) return setError("The file is larger than the upload limit.");
    setError(null);
    setStep("uploading");
    // Set once the API has made the version, so a failure before its file arrives takes it back.
    let waiting: string | null = null;
    try {
      const ticket = await actions.start({
        title: (String(data.get("title") ?? "").trim() || file.name).slice(0, 200),
        kind: data.get("upload_kind") === "logo" ? "logo" : "image",
        filename: file.name.slice(0, 255),
        contentType: type,
        size: file.size,
        tags: String(data.get("tags") ?? "")
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      });
      if (!ticket.ok) return setError(ticket.error);
      waiting = ticket.versionId;
      const body = new FormData();
      for (const [k, v] of Object.entries(ticket.fields)) body.append(k, v);
      body.append("file", file);
      const sent = await fetch(ticket.url, { method: "POST", body }).catch(() => null);
      if (!sent?.ok) {
        await actions.cancel(ticket.versionId).catch(() => undefined);
        waiting = null;
        await actions.refresh().catch(() => undefined);
        router.refresh();
        return setError("The file could not be sent to storage. Try again.");
      }
      const problem = await actions.complete(ticket.versionId);
      if (problem) {
        // Storage has no file for it after all: the waiting version is taken back too.
        await actions.cancel(ticket.versionId).catch(() => undefined);
        waiting = null;
        router.refresh();
        return setError(problem);
      }
      waiting = null;
      setStep("checking");
      let status = "verifying";
      for (let i = 0; i < 60 && IN_PROGRESS.has(status); i++) {
        await new Promise((r) => setTimeout(r, i < 5 ? 500 : 2000));
        status = await actions.status(ticket.versionId);
      }
      // A refused file says why (too big, not really a picture), not only that it was refused.
      setReason(status === "rejected" ? await actions.refusal(ticket.versionId).catch(() => null) : null);
      // The person said the file is their own: record it, so a post may show it at once
      // (without it the checks refuse the post: no right to use it is recorded).
      let noted: string | null = null;
      if (status === "stored" && actions.own && data.get("own") === "on") {
        noted = await actions.own(ticket.assetId);
      }
      setResult(status);
      setOwnNote(
        noted ??
          (status === "stored" && newAsset && data.get("own") !== "on"
            ? "To use it in a post, open it below and record your right to use it."
            : null),
      );
      form.reset();
      await actions.refresh();
      router.refresh();
    } catch {
      // The server could not be reached: the button comes back and the version waiting for
      // its file is taken back once the server answers again (or at the next upload).
      if (waiting) void actions.cancel(waiting).catch(() => undefined);
      setError(UPLOAD_UNREACHABLE);
    } finally {
      setStep("idle");
    }
  }

  return (
    <form
      className="flex flex-col gap-4"
      action={earlyAction}
      onSubmit={(e) => {
        e.preventDefault();
        void submit(e.currentTarget);
      }}
    >
      {error ? <InlineAlert tone="danger" title={error} /> : null}
      {early && !error && !result ? <InlineAlert tone="warning" title={early} /> : null}
      {result ? (
        <InlineAlert
          tone={result === "stored" ? "success" : IN_PROGRESS.has(result) ? "info" : "warning"}
          title={RESULT[result] ?? (IN_PROGRESS.has(result) ? "Still being checked." : `Finished: ${result}.`)}
        >
          {result === "rejected" && reason ? reason : ownNote}
        </InlineAlert>
      ) : null}
      {newAsset ? (
        <>
          <Field id="upload-title" label="Title">
            <Input id="upload-title" name="title" maxLength={200} required />
          </Field>
          <Field id="upload-kind" label="Kind">
            <Select id="upload-kind" name="upload_kind" defaultValue="image">
              <option value="image">Image</option>
              <option value="logo">Logo</option>
            </Select>
          </Field>
          <Field id="upload-tags" label="Tags (optional)" hint="Separate tags with commas.">
            <Input id="upload-tags" name="tags" maxLength={500} />
          </Field>
          {actions.own ? (
            <label className="flex items-start gap-2 text-[0.8125rem]">
              <input type="checkbox" name="own" className="mt-0.5" />
              <span>
                This is our own photo or logo: we took it or made it, so we may use it in our posts.
                <span className="block text-fg-muted">Leave it unticked for someone else&apos;s file, and record its licence on its page.</span>
              </span>
            </label>
          ) : null}
        </>
      ) : null}
      <Field id="upload-file" label="Image" hint={`PNG, JPEG or WebP, up to ${Math.round(maxBytes / 1024 / 1024)} MB.`}>
        <Input id="upload-file" name="file" type="file" accept={IMAGE_TYPES.join(",")} required className="py-1.5" />
      </Field>
      <div>
        <Button type="submit" disabled={!hydrated || step !== "idle"} aria-busy={!hydrated || step !== "idle"}>
          {step === "uploading" ? "Uploading…" : step === "checking" ? "Checking…" : newAsset ? "Upload" : "Upload new version"}
        </Button>
      </div>
    </form>
  );
}

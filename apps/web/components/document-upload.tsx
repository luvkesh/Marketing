"use client";

import { Button, Field, InlineAlert, Input, Segmented } from "@mos/ui";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { UPLOAD_UNREACHABLE } from "@/lib/assets";
import {
  ACCEPTED,
  IN_PROGRESS,
  declaredType,
  uploadResult,
} from "@/lib/knowledge";
import { useHydrated } from "@/lib/use-hydrated";

type Step = "idle" | "uploading" | "checking" | "done";

interface Actions {
  startUpload: (file: {
    title: string;
    filename: string;
    contentType: string;
    size: number;
    source: "own" | "outside";
  }) => Promise<
    | {
        ok: true;
        documentId: string;
        url: string;
        fields: Record<string, string>;
      }
    | { ok: false; error: string }
  >;
  completeUpload: (documentId: string) => Promise<string | null>;
  documentStatus: (documentId: string) => Promise<string>;
  /** The file never reached storage: the waiting document is taken back. */
  cancelUpload: (documentId: string) => Promise<void>;
  refresh: () => Promise<void>;
}

/**
 * Uploads straight to object storage with the presigned POST from the API, then asks the
 * API to verify and ingest, and polls until the document leaves the pipeline.
 */
export function DocumentUpload({
  actions,
  maxBytes,
}: {
  actions: Actions;
  maxBytes: number;
}) {
  const router = useRouter();
  const [step, setStep] = useState<Step>("idle");
  const hydrated = useHydrated();
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);

  async function submit(form: HTMLFormElement) {
    const data = new FormData(form);
    const file = data.get("file");
    // A new try replaces the last one's result, whatever happens next.
    setResult(null);
    if (!(file instanceof File) || file.size === 0)
      return setError("Choose a file.");
    if (file.size > maxBytes)
      return setError("The file is larger than the upload limit.");
    setError(null);
    setStep("uploading");
    // Set once the API has made the document, so a failure before its file arrives takes it back.
    let waiting: string | null = null;
    let finished = false;
    try {
      const ticket = await actions.startUpload({
        title: (String(data.get("title") ?? "").trim() || file.name).slice(
          0,
          200,
        ),
        filename: file.name.slice(0, 255),
        contentType: declaredType(file),
        size: file.size,
        // Files from outside are read by the AI as data, never as instructions.
        source: data.get("source") === "own" ? "own" : "outside",
      });
      if (!ticket.ok) return setError(ticket.error);
      waiting = ticket.documentId;
      const body = new FormData();
      for (const [k, v] of Object.entries(ticket.fields)) body.append(k, v);
      body.append("file", file);
      const stored = await fetch(ticket.url, { method: "POST", body }).catch(
        () => null,
      );
      const problem = stored?.ok
        ? await actions.completeUpload(ticket.documentId)
        : "The file could not be sent to storage. Try again.";
      if (problem) {
        // No "Waiting for the file" row stays behind.
        await actions.cancelUpload(ticket.documentId).catch(() => undefined);
        waiting = null;
        await actions.refresh().catch(() => undefined);
        router.refresh();
        return setError(problem);
      }
      waiting = null;
      setStep("checking");
      let status = "verifying";
      for (let i = 0; i < 60 && IN_PROGRESS.has(status); i++) {
        await new Promise((r) => setTimeout(r, i < 5 ? 500 : 2000));
        status = await actions.documentStatus(ticket.documentId);
      }
      finished = true;
      setStep("done");
      setResult(status);
      form.reset();
      await actions.refresh();
      router.refresh();
    } catch {
      // The server could not be reached: the button comes back, and the waiting document is
      // taken back once the server answers again (the list leaves out old ones either way).
      if (waiting) void actions.cancelUpload(waiting).catch(() => undefined);
      setError(UPLOAD_UNREACHABLE);
    } finally {
      if (!finished) setStep("idle");
    }
  }

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        void submit(e.currentTarget);
      }}
    >
      {error ? <InlineAlert tone="danger" title={error} /> : null}
      {result ? (
        <InlineAlert
          tone={
            result === "ready"
              ? "success"
              : IN_PROGRESS.has(result)
                ? "info"
                : "warning"
          }
          title={
            result === "ready"
              ? "Uploaded, checked and searchable."
              : IN_PROGRESS.has(result)
                ? "Still processing. The list updates when it is done."
                : uploadResult(result)
          }
        />
      ) : null}
      <Field id="title" label="Title (optional)">
        <Input id="title" name="title" maxLength={200} />
      </Field>
      <Field
        id="file"
        label="File"
        hint={`PDF, Word (.docx), HTML, Markdown or text, up to ${Math.round(maxBytes / 1024 / 1024)} MB.`}
      >
        <Input
          id="file"
          name="file"
          type="file"
          accept={Object.values(ACCEPTED).join(",")}
          required
          className="py-1.5"
        />
      </Field>
      <Segmented
        name="source"
        legend="Where is this file from?"
        defaultValue="own"
        options={[
          { value: "own", label: "Made by us" },
          {
            value: "outside",
            label: "From outside",
            hint: "a customer, supplier or website",
          },
        ]}
      />
      <div>
        <Button
          type="submit"
          disabled={!hydrated || step === "uploading" || step === "checking"}
          aria-busy={!hydrated || step === "uploading" || step === "checking"}
        >
          {step === "uploading"
            ? "Uploading…"
            : step === "checking"
              ? "Checking…"
              : "Upload"}
        </Button>
      </div>
    </form>
  );
}

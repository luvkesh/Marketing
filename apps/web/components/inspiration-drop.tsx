"use client";

import { Button, Field, InlineAlert, Input, Select } from "@mos/ui";
import { useRouter } from "next/navigation";
import { useState, type DragEvent } from "react";

import { IMAGE_TYPES, IN_PROGRESS, type ImageType, imageType } from "@/lib/assets";
import { INSPIRATION_TAG, SOURCES } from "@/lib/inspirations";

type Ticket =
  | { ok: true; assetId: string; versionId: string; url: string; fields: Record<string, string> }
  | { ok: false; error: string };

interface Actions {
  start: (file: {
    title: string;
    kind: "image" | "logo";
    filename: string;
    contentType: ImageType;
    size: number;
    tags: string[];
  }) => Promise<Ticket>;
  complete: (versionId: string) => Promise<string | null>;
  status: (versionId: string) => Promise<string>;
  keep: (file: { assetId: string; title: string; source: string; note: string | null }) => Promise<string | null>;
}

/**
 * Drag a picture in (a competitor's post, an ad from another industry, a meme that is going
 * round), or tap to choose one. It is uploaded to the media library like any file, checked,
 * and kept as an inspiration: a reference only, so it never goes out in a post itself.
 */
export function InspirationDrop({ actions, maxBytes }: { actions: Actions; maxBytes: number }) {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  function pick(f: File | undefined | null) {
    setDone(null);
    if (!f) return;
    if (!imageType(f)) return setError("Use a PNG, JPEG or WebP picture.");
    if (f.size > maxBytes) return setError("The picture is larger than the upload limit.");
    setError(null);
    setFile(f);
  }

  function dropped(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setOver(false);
    pick(e.dataTransfer.files[0]);
  }

  async function send(form: HTMLFormElement) {
    if (!file) return setError("Drop or choose a picture first.");
    const type = imageType(file);
    if (!type) return setError("Use a PNG, JPEG or WebP picture.");
    const data = new FormData(form);
    const title = (String(data.get("title") ?? "").trim() || file.name).slice(0, 200);
    const note = String(data.get("note") ?? "").trim() || null;
    const source = String(data.get("source") ?? "competitor");
    setBusy(true);
    setError(null);
    try {
      const ticket = await actions.start({
        title,
        kind: "image",
        filename: file.name.slice(0, 255),
        contentType: type,
        size: file.size,
        tags: [INSPIRATION_TAG],
      });
      if (!ticket.ok) return setError(ticket.error);
      const body = new FormData();
      for (const [k, v] of Object.entries(ticket.fields)) body.append(k, v);
      body.append("file", file);
      const sent = await fetch(ticket.url, { method: "POST", body }).catch(() => null);
      if (!sent?.ok) return setError("The picture could not be sent to storage. Try again.");
      const problem = await actions.complete(ticket.versionId);
      if (problem) return setError(problem);
      let status = "verifying";
      for (let i = 0; i < 60 && IN_PROGRESS.has(status); i++) {
        await new Promise((r) => setTimeout(r, i < 5 ? 500 : 2000));
        status = await actions.status(ticket.versionId);
      }
      if (status !== "stored" && status !== "duplicate") {
        return setError(status === "rejected" ? "The checks refused the picture." : "The picture could not be checked. Try again.");
      }
      const kept = await actions.keep({ assetId: ticket.assetId, title, source, note });
      if (kept) return setError(kept);
      setFile(null);
      form.reset();
      setDone(`Added "${title}". Tick it when you ask your AI team for a post.`);
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        void send(e.currentTarget);
      }}
    >
      {error ? <InlineAlert tone="danger" title={error} /> : null}
      {done ? <InlineAlert tone="success" title={done} /> : null}
      <div
        className="mos-drop"
        data-over={over ? "true" : "false"}
        data-testid="inspiration-drop"
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={dropped}
      >
        <strong>{file ? file.name : "Drop a picture here"}</strong>
        <span>{file ? "Say what it is below, then add it." : "A competitor's post, an ad you liked, a meme going round. Or tap to choose one."}</span>
        <input
          type="file"
          name="file"
          accept={IMAGE_TYPES.join(",")}
          aria-label="Choose a picture"
          onChange={(e) => pick(e.currentTarget.files?.[0])}
        />
      </div>
      {file ? (
        <>
          <Field id="drop-title" label="What it is">
            <Input id="drop-title" name="title" maxLength={200} placeholder="Their Diwali reel" />
          </Field>
          <Field id="drop-source" label="Where it comes from">
            <Select id="drop-source" name="source" defaultValue="competitor">
              {SOURCES.map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </Select>
          </Field>
          <Field id="drop-note" label="What to take from it (optional)" hint="The look, the joke, the hook, the format.">
            <Input id="drop-note" name="note" maxLength={1000} />
          </Field>
          <div>
            <Button type="submit" disabled={busy}>
              {busy ? "Adding…" : "Add the picture"}
            </Button>
          </div>
        </>
      ) : null}
    </form>
  );
}

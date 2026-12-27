"use client";

import { Button, Field, InlineAlert, Input, Select } from "@mos/ui";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState, type DragEvent } from "react";

import { IMAGE_TYPES, IN_PROGRESS, type ImageType, imageType, UPLOAD_UNREACHABLE } from "@/lib/assets";
import { fieldsOf, ownFields } from "@/lib/form-fields";
import { INSPIRATION_TAG, SOURCES } from "@/lib/inspirations";
import { useHydrated } from "@/lib/use-hydrated";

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
  /** The picture to keep once checked: the brand's earlier copy when it already had this one. */
  kept: (versionId: string) => Promise<{ assetId: string; versionId: string } | null>;
  status: (versionId: string) => Promise<string>;
  /** Why the checks refused a picture, in words. */
  refusal?: (versionId: string) => Promise<string | null>;
  /** The picture never reached storage: the empty upload is taken back. */
  cancel?: (versionId: string) => Promise<void>;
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
  const hydrated = useHydrated();
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const ref = useRef<HTMLFormElement>(null);
  // The chosen picture, shown small in the zone so it is plain which one is about to be added.
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview);
    },
    [preview],
  );

  function pick(f: File | undefined | null) {
    setDone(null);
    // The picture is kept here, not in the input, so the same file can be chosen again later.
    if (input.current) input.current.value = "";
    if (!f) return;
    if (!imageType(f)) return setError("Use a PNG, JPEG or WebP picture.");
    if (f.size > maxBytes) return setError("The picture is larger than the upload limit.");
    setError(null);
    setFile(f);
  }

  /** Takes the chosen picture out again, before anything is uploaded. */
  function remove() {
    setFile(null);
    setError(null);
    setDone(null);
    if (input.current) input.current.value = "";
  }

  function dropped(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setOver(false);
    pick(e.dataTransfer.files[0]);
  }

  async function send(form: HTMLFormElement, data: FormData) {
    if (!file) return setError("Drop or choose a picture first.");
    const type = imageType(file);
    if (!type) return setError("Use a PNG, JPEG or WebP picture.");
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
      if (!sent?.ok) {
        await actions.cancel?.(ticket.versionId).catch(() => undefined);
        return setError("The picture could not be sent to storage. Try again.");
      }
      const problem = await actions.complete(ticket.versionId);
      if (problem) return setError(problem);
      let status = "verifying";
      for (let i = 0; i < 60 && IN_PROGRESS.has(status); i++) {
        await new Promise((r) => setTimeout(r, i < 5 ? 500 : 2000));
        status = await actions.status(ticket.versionId);
      }
      if (status !== "stored" && status !== "duplicate") {
        const why = status === "rejected" ? await actions.refusal?.(ticket.versionId).catch(() => null) : null;
        return setError(
          status === "rejected" ? `The checks refused the picture.${why ? ` ${why}` : ""}` : "The picture could not be checked. Try again.",
        );
      }
      // A picture the brand already had is kept once: the earlier copy becomes the inspiration.
      const picture = await actions.kept(ticket.versionId);
      if (!picture) return setError("The picture could not be checked. Try again.");
      const refused = await actions.keep({ assetId: picture.assetId, title, source, note });
      if (refused) return setError(refused);
      setFile(null);
      form.reset();
      setDone(
        status === "duplicate"
          ? `Added "${title}", using the copy of this picture already in your media library. Tick it when you ask your AI team for a post.`
          : `Added "${title}". Tick it when you ask your AI team for a post.`,
      );
      router.refresh();
    } catch {
      setError(UPLOAD_UNREACHABLE);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="flex flex-col gap-3"
      // The picture goes up from the page's own script, so nothing can be sent before it is
      // ready: there is no "Add the picture" button until a picture is chosen, which needs the
      // script too. The action is named all the same, so a form React has not taken over yet
      // can never go out as a plain GET; React runs it only if onSubmit did not handle the press.
      action={(data) => {
        if (ref.current) void send(ref.current, ownFields(data));
      }}
      ref={ref}
      onSubmit={(e) => {
        e.preventDefault();
        void send(e.currentTarget, fieldsOf(e.currentTarget));
      }}
    >
      {error ? <InlineAlert tone="danger" title={error} /> : null}
      {done ? <InlineAlert tone="success" title={done} /> : null}
      <div
        className="mos-dropzone"
        data-over={over ? "true" : "false"}
        data-chosen={file ? "true" : "false"}
        data-testid="inspiration-drop"
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={dropped}
      >
        {file && preview ? (
          <>
            <Image src={preview} alt="" width={88} height={88} unoptimized className="mos-drop-thumb" />
            <strong className="mos-drop-file">{file.name}</strong>
            <span>Say what it is below, then add it.</span>
            <div className="mos-drop-buttons">
              <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={() => input.current?.click()}>
                Choose another
              </Button>
              <Button type="button" variant="secondary" size="sm" disabled={busy} onClick={remove}>
                Remove the picture
              </Button>
            </div>
          </>
        ) : (
          <>
            <strong>Drop a picture here</strong>
            <span>A competitor&apos;s post, an ad you liked, a meme going round. Or tap to choose one.</span>
          </>
        )}
        {/* The title replaces the browser's own "No file chosen" tip. The name starts with the
            words on the box, so a voice user can say what they see (WCAG 2.5.3). */}
        <input
          ref={input}
          type="file"
          accept={IMAGE_TYPES.join(",")}
          aria-label={file ? "Choose another picture" : "Drop a picture here, or choose one"}
          title={file ? "Choose another picture" : "Drop a picture here, or choose one"}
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
            <Button type="submit" disabled={!hydrated || busy} aria-busy={!hydrated || busy}>
              {busy ? "Adding…" : "Add the picture"}
            </Button>
          </div>
        </>
      ) : null}
    </form>
  );
}

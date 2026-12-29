"use client";

import { goalsLink } from "@/lib/kept-words";
import { Button, Disclosure, Field, InlineAlert, Input, OptionTiles, Segmented, Select } from "@mos/ui";
import { Film, Link2, X } from "lucide-react";
import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useActionState, useEffect, useMemo, useRef, useState, type DragEvent } from "react";

import { IN_PROGRESS } from "@/lib/assets";
import {
  allLinks,
  type BoxState,
  cleanLink,
  creditsFor,
  fileKind,
  type FileKind,
  inspirationCount,
  type Make,
  MAKES,
  MAX_FILES,
  MAX_INSPIRATIONS,
  MAX_LINKS,
  MAX_REFERENCES,
  maxWordsFor,
  type MediaModel,
  modelLine,
  modelsFor,
  type Sent,
  sentValue,
  startPicture,
  SEND_FAILED,
  VIDEO_TYPE,
  wordsLimitProblem,
} from "@/lib/create-box";
import { announce } from "@/lib/focus";
import type { FormState } from "@/lib/form";
import { fieldsOf, ownFields } from "@/lib/form-fields";
import { putBackAll, type Restorable } from "@/lib/form-put-back";
import { onArrival, recoverFrom, somethingKept, takeTyped, useLeaveWarning, useRefreshKeep } from "@/lib/form-recover";
import { formIdentity, restoredNote, wasReloaded, type ResumeEntry, type ResumeReason } from "@/lib/form-resume";
import { useHydrated } from "@/lib/use-hydrated";

import { PromptBox } from "./prompt-box";

type Ticket =
  | {
      ok: true;
      assetId: string;
      versionId: string;
      url: string;
      fields: Record<string, string>;
    }
  | { ok: false; error: string };

interface Actions {
  start: (file: {
    title: string;
    kind: "image" | "video";
    filename: string;
    contentType: "image/png" | "image/jpeg" | "image/webp" | "video/mp4";
    size: number;
    tags: string[];
  }) => Promise<Ticket>;
  complete: (versionId: string) => Promise<string | null>;
  status: (versionId: string) => Promise<string>;
  /** Why the checks refused a file, in words. */
  refusal?: (versionId: string) => Promise<string | null>;
  /** A file that never reached storage: the empty upload is taken back. */
  cancel?: (versionId: string) => Promise<void>;
  kept: (versionId: string) => Promise<{ assetId: string; versionId: string } | null>;
  owned: (assetId: string) => Promise<string | null>;
  make: (prev: FormState, form: FormData) => Promise<BoxState>;
  /** The same, for a press made before the page's scripts are ready (the browser posts the form). */
  early: (prev: BoxState, form: FormData) => Promise<BoxState>;
}


interface Added {
  key: string;
  file: File;
  kind: FileKind;
  preview: string;
}

/** Fields the box holds in its own state; the rest are kept and put back as the form holds them. */
const OWN_STATE = new Set(["make", "make_choice", "words", "links", "link_draft", "model", "model_choice", "seconds", "ours"]);

/** The tag files put in the creation box carry in the media library. */
const STUDIO_TAG = "studio";

const PICTURE_SHAPES = [
  ["1:1", "Square"],
  ["4:5", "Portrait (4:5)"],
  ["9:16", "Story (9:16)"],
  ["16:9", "Wide (16:9)"],
] as const;
const VIDEO_SHAPES = [
  ["9:16", "Reel or Short (9:16)"],
  ["1:1", "Square"],
  ["16:9", "Wide (16:9)"],
] as const;

/**
 * One box at the top of the Studio: choose a post, a picture or a video; add pictures,
 * videos and links; say what you want in one text area (with Refine); pick the model by
 * effort, with what it costs in credits and what to expect. Files are uploaded to the media
 * library and checked first, then the AI team makes it.
 */

export function CreateBox({
  actions,
  models,
  channels,
  goals,
  day,
  maxBytes,
  canPlan,
  initialMake = "post",
  initialWords = "",
  inspirationId,
  inspirationTitle,
  goalsHref,
}: {
  /** Where goals are set, for a business that has none yet. */
  goalsHref?: string;
  actions: Actions;
  models: MediaModel[];
  channels: { value: string; label: string; group: string }[];
  goals: { id: string; name: string }[];
  day: string;
  maxBytes: number;
  canPlan: boolean;
  initialMake?: Make;
  initialWords?: string;
  /** An inspiration the post must cover (its "Make a post" was pressed). */
  inspirationId?: string;
  inspirationTitle?: string;
}) {
  const router = useRouter();
  // A press before the page's scripts are ready is posted by the browser itself, to this
  // action; the page then comes back with its answer (and, if it did not work, the words).
  const [early, earlyAction] = useActionState(actions.early, {});
  const makes = MAKES.filter((m) => (m.value === "post" ? canPlan : models.some((x) => x.kind === m.value)));
  const firstMake = early.make ?? initialMake;
  const [make, setMake] = useState<Make>(
    makes.some((m) => m.value === firstMake) ? (firstMake as Make) : (makes[0]?.value ?? "post"),
  );
  const [words, setWords] = useState(early.words ?? initialWords);
  // The inspiration is covered by one post: once that post is made, the next one starts afresh.
  const [covering, setCovering] = useState(Boolean(inspirationId) && !early.ok);
  const [seconds, setSeconds] = useState(5);
  const [files, setFiles] = useState<Added[]>([]);
  const [links, setLinks] = useState<string[]>([]);
  const [draftLink, setDraftLink] = useState("");
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  // False in the server's page and until the scripts are ready: files can only be added then.
  const hydrated = useHydrated();
  const [error, setError] = useState<string | null>(early.error ?? null);
  const [done, setDone] = useState<string | null>(early.ok ?? null);
  const [made, setMade] = useState<BoxState["made"]>(early.made);
  const { list, first } = modelsFor(models, make);
  const [model, setModel] = useState<string | undefined>(first);
  const input = useRef<HTMLInputElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  // Said once what was typed is back after signing in again or an app update.
  const [restored, setRestored] = useState<string | null>(null);
  const pathname = usePathname();
  const search = useSearchParams().toString();
  // After signing in again the person comes back to this exact page, query included.
  const here = search ? `${pathname}?${search}` : pathname;
  // The box is told apart from other forms by the inspiration it covers, if any.
  const identity = formIdentity("create-box", inspirationId ? [["inspiration_ids", inspirationId]] : []);
  // The page is being left on purpose (sign in again, reload): no "Leave the page?" question.
  const leaving = useRef(false);
  // Typed words, links or files not yet sent: Refresh or closing the page asks first (r6-02).
  const unsaved = () => (words.trim() !== "" && words !== initialWords) || links.length > 0 || files.length > 0 || draftLink.trim() !== "";
  useLeaveWarning(unsaved, leaving);
  // What was typed, the links and the choices come back after a Refresh (lib/form-resume.ts
  // `refresh`); a file cannot be kept, so the note asks for it again.
  const backYet = useRef(false);
  const refreshKeep = useRefreshKeep({
    unsaved,
    entry: () => entryOf("refresh"),
    where: () => ({ path: pathname, identity }),
    ready: () => backYet.current,
    leaving,
  });

  /** What the box holds now, for the web server to keep while the page is left. */
  function entryOf(reason: ResumeReason): ResumeEntry | null {
    const form = formRef.current;
    if (!form) return null;
    // The other fields (where, when, goal, shape, length) as the form holds them.
    const rest: [string, string][] = [];
    for (const [name, value] of ownFields(new FormData(form)).entries()) {
      if (typeof value !== "string" || OWN_STATE.has(name)) continue;
      rest.push([name, value]);
    }
    return {
      reason,
      path: pathname,
      identity,
      fields: [
        ["make", make],
        ["words", words],
        ...links.map((l): [string, string] => ["links", l]),
        ...(model ? [["model", model] as [string, string]] : []),
        ...rest,
      ],
      ...(files.length > 0 ? { files: true } : {}),
      at: Date.now(),
    };
  }

  // Back on the page after signing in again or an app update: put back what was typed, once,
  // and only into a box nobody has typed in since (r6-03, r6-01).
  useEffect(() => {
    if (!somethingKept() || !onArrival()) {
      backYet.current = true;
      return;
    }
    let live = true;
    void takeTyped(pathname, identity, wasReloaded()).then((entry) => {
      backYet.current = true;
      const form = formRef.current;
      if (!live || !entry || !form || entry.reason === "early") return;
      const value = (name: string) => entry.fields.find(([n]) => n === name)?.[1];
      const kind = value("make");
      setWords((now) => {
        if (now !== (early.words ?? initialWords)) return now;
        return value("words") ?? now;
      });
      if (kind && makes.some((m) => m.value === kind)) {
        setMake(kind as Make);
        setModel(value("model") ?? modelsFor(models, kind as Make).first);
      }
      const keptLinks = entry.fields.filter(([n]) => n === "links").map(([, v]) => v);
      if (keptLinks.length) setLinks((now) => (now.length ? now : keptLinks.slice(0, MAX_LINKS)));
      const seconds = Number(value("seconds"));
      if (seconds === 5 || seconds === 9) setSeconds(seconds);
      // The other fields show once the kind is drawn.
      const rest = entry.fields.filter(([n]) => !OWN_STATE.has(n));
      window.setTimeout(() => {
        if (live && form.isConnected) void putBackAll(() => form.elements as unknown as Iterable<Restorable>, rest);
      }, 0);
      setRestored(restoredNote(entry.reason, { files: entry.files === true }));
      // Kept again (from the words as they are now), so a second Refresh still finds them.
      if (entry.reason === "refresh") window.setTimeout(() => refreshKeep.changed(), 0);
    });
    return () => {
      live = false;
    };
    // Once, when the box first shows.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Anything the box keeps in its own state changed: keep it for a Refresh a moment from now.
  useEffect(() => {
    refreshKeep.changed();
  }, [words, links, files, draftLink, make, model, seconds, refreshKeep]);
  // A save that did not go through keeps the words for a Refresh again (a press forgot them).
  useEffect(() => {
    if (error) refreshKeep.changed();
  }, [error, refreshKeep]);

  // Previews are freed once a file is taken out or the box goes.
  const previews = useRef(new Set<string>());
  useEffect(
    () => () => {
      for (const url of previews.current) URL.revokeObjectURL(url);
    },
    [],
  );

  const pictures = files.filter((f) => f.kind === "picture").length;
  const videos = files.length - pictures;
  const every = useMemo(() => allLinks(links, words), [links, words]);
  const chosen = list.find((m) => m.key === model);
  const problem = check();

  function check(): string | null {
    // A box switched from a video to a post can hold more than a post takes: said, never cut.
    if (words.length > maxWordsFor(make)) return wordsLimitProblem(make, words.length);
    if (make === "picture" && pictures > MAX_REFERENCES) return `A picture can follow up to ${MAX_REFERENCES} of your pictures.`;
    if (make === "picture" && pictures > 0 && chosen && !chosen.takes_pictures) {
      return `${chosen.label} draws from words only. Pick another to use your pictures.`;
    }
    if (make === "post" && inspirationCount(words, every.length, pictures) + (covering ? 1 : 0) > MAX_INSPIRATIONS) {
      return `A post covers your words plus up to ${MAX_INSPIRATIONS - 1} links and pictures.`;
    }
    return null;
  }

  function add(list: FileList | null | undefined) {
    setDone(null);
    setMade(undefined);
    // Copied first: clearing the input empties its live FileList.
    const picked = list ? Array.from(list) : [];
    if (input.current) input.current.value = "";
    const next: Added[] = [];
    for (const file of picked) {
      const kind = fileKind(file);
      if (!kind) return setError(`${file.name} is not a PNG, JPEG or WebP picture or an MP4 video.`);
      if (file.size > maxBytes) return setError(`${file.name} is larger than the upload limit.`);
      const preview = URL.createObjectURL(file);
      previews.current.add(preview);
      next.push({
        key: `${file.name}-${file.size}-${file.lastModified}-${Math.random()}`,
        file,
        kind,
        preview,
      });
    }
    if (files.length + next.length > MAX_FILES) return setError(`Add up to ${MAX_FILES} files.`);
    setError(null);
    setFiles((f) => [...f, ...next]);
  }

  /** A file named like a picture whose preview cannot be drawn is not a picture: it is taken out at once. */
  function unreadable(f: Added) {
    remove(f.key);
    setError(`${f.file.name} could not be opened as a picture, so it was taken out. Add a PNG, JPEG or WebP picture.`);
  }

  function remove(key: string) {
    setFiles((list) =>
      list.filter((f) => {
        if (f.key !== key) return true;
        URL.revokeObjectURL(f.preview);
        previews.current.delete(f.preview);
        return false;
      }),
    );
  }

  function addLink() {
    const link = cleanLink(draftLink);
    if (!link) return setError("A link starts with https:// or http://.");
    if (links.length >= MAX_LINKS) return setError(`Add up to ${MAX_LINKS} links.`);
    setError(null);
    if (!links.includes(link)) setLinks((l) => [...l, link]);
    setDraftLink("");
  }

  async function upload(f: Added, ours: boolean): Promise<Sent | string> {
    const type = f.kind === "video" ? VIDEO_TYPE : (f.file.type as "image/png" | "image/jpeg" | "image/webp");
    const ticket = await actions.start({
      title: f.file.name.slice(0, 200),
      kind: f.kind === "video" ? "video" : "image",
      filename: f.file.name.slice(0, 255),
      contentType: type,
      size: f.file.size,
      tags: [STUDIO_TAG],
    });
    if (!ticket.ok) return ticket.error;
    const body = new FormData();
    for (const [k, v] of Object.entries(ticket.fields)) body.append(k, v);
    body.append("file", f.file);
    const sent = await fetch(ticket.url, { method: "POST", body }).catch(() => null);
    if (!sent?.ok) {
      await actions.cancel?.(ticket.versionId).catch(() => undefined);
      return `${f.file.name} could not be sent to storage. Try again.`;
    }
    const problem = await actions.complete(ticket.versionId);
    if (problem) {
      await actions.cancel?.(ticket.versionId).catch(() => undefined);
      return problem;
    }
    let status = "verifying";
    for (let i = 0; i < 60 && IN_PROGRESS.has(status); i++) {
      await new Promise((r) => setTimeout(r, i < 5 ? 500 : 2000));
      status = await actions.status(ticket.versionId);
    }
    if (status !== "stored" && status !== "duplicate") {
      if (status !== "rejected") return `${f.file.name} could not be checked. Try again.`;
      const why = await actions.refusal?.(ticket.versionId).catch(() => null);
      return `The checks refused ${f.file.name}.${why ? ` ${why}` : ""}`;
    }
    // A file the brand already had is kept once: the earlier copy is the one to use.
    const kept = await actions.kept(ticket.versionId);
    if (!kept) return `${f.file.name} could not be checked. Try again.`;
    if (ours) {
      const problem = await actions.owned(kept.assetId);
      if (problem) return problem;
    }
    return {
      kind: f.kind,
      type,
      assetId: kept.assetId,
      versionId: kept.versionId,
    };
  }

  async function send(el: HTMLFormElement) {
    if (problem) return setError(problem);
    if (!words.trim()) return setError("Say what you want made.");
    const data = fieldsOf(el);
    const ours = data.get("ours") === "on";
    // On its way to be made: a Refresh after this does not bring the words back.
    refreshKeep.forget();
    setError(null);
    setDone(null);
    setMade(undefined);
    setRestored(null);
    try {
      const sent: Sent[] = [];
      for (const [i, f] of files.entries()) {
        setBusy(files.length > 1 ? `Adding file ${i + 1} of ${files.length}…` : "Adding your file…");
        const r = await upload(f, ours);
        if (typeof r === "string") return setError(r);
        sent.push(r);
      }
      setBusy(make === "post" ? "Asking your AI team…" : "Making it…");
      data.set("make", make);
      data.set("words", words);
      data.delete("links");
      for (const l of links) data.append("links", l);
      for (const s of sent) data.append("files", sentValue(s));
      if (model) data.set("model", model);
      const result = await actions.make({}, data);
      if (result.error) return setError([result.error, ...(result.details ?? [])].join(" "));
      // Only a video can use a video: for a post or a picture it is kept in the media library.
      const kept = make !== "video" && videos > 0 ? ` Your ${videos === 1 ? "video is" : "videos are"} in your media library.` : "";
      setDone(`${result.ok ?? "Done."}${kept}`);
      setMade(result.made);
      if (make === "post") setCovering(false);
      setWords("");
      setLinks([]);
      for (const f of files) URL.revokeObjectURL(f.preview);
      setFiles([]);
      router.refresh();
    } catch (error) {
      // The sign-in ended or the app was updated: the words are kept, the page signs in again
      // or reloads, and they come back here (lib/form-recover.ts, as in ActionForm). Anything
      // else: the server could not be reached (a dropped connection, a restart), words kept.
      try {
        setError((await recoverFrom(error, { entryOf, here, leaving: () => (leaving.current = true) })) ?? SEND_FAILED);
      } catch {
        setError(SEND_FAILED);
      }
    } finally {
      setBusy(null);
    }
  }

  function dropped(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setOver(false);
    add(e.dataTransfer.files);
  }

  const start =
    make === "video"
      ? startPicture(
          files.map((f) => ({
            kind: f.kind,
            type: f.file.type,
            assetId: "",
            versionId: "",
          })),
        )
      : undefined;

  return (
    <form
      ref={formRef}
      className="flex flex-col gap-4"
      data-testid="create-box"
      action={earlyAction}
      onSubmit={(e) => {
        e.preventDefault();
        void send(e.currentTarget);
      }}
      // The other fields (where, when, goal, shape, length) live in the form itself.
      onInput={() => refreshKeep.changed()}
      onChange={() => refreshKeep.changed()}
    >
      <Segmented
        name="make_choice"
        legend="What to make"
        hideLegend
        options={makes.map((m) => ({ value: m.value, label: m.label }))}
        value={make}
        onValueChange={(v) => {
          // A new kind picks that kind's usual model.
          setMake(v as Make);
          setDone(null);
          setMade(undefined);
          setError(null);
          setModel(modelsFor(models, v as Make).first);
        }}
      />

      <div
        className="mos-dropzone"
        data-over={over ? "true" : "false"}
        data-testid="create-drop"
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={dropped}
      >
        <strong>Drop pictures and videos here</strong>
        <span className="text-[0.8125rem]">
          {hydrated ? <>or tap to choose. PNG, JPEG, WebP or MP4, up to {MAX_FILES}.</> : "Getting ready…"}
        </span>
        <input
          ref={input}
          type="file"
          multiple
          accept="image/png,image/jpeg,image/webp,video/mp4"
          aria-label="Drop pictures and videos here, or choose files"
          disabled={!hydrated}
          onChange={(e) => add(e.currentTarget.files)}
        />
      </div>

      {files.length > 0 ? (
        <ul className="mos-create-files" aria-label="Files you added">
          {files.map((f) => (
            <li key={f.key} className="mos-create-file">
              {f.kind === "picture" ? (
                <Image src={f.preview} alt="" width={88} height={88} unoptimized onError={() => unreadable(f)} />
              ) : (
                <span className="mos-create-file-video" aria-hidden="true">
                  <Film className="size-6" />
                </span>
              )}
              <span className="mos-create-file-name" title={f.file.name}>
                {f.file.name}
              </span>
              <button type="button" className="mos-create-file-remove" aria-label={`Remove ${f.file.name}`}
                onClick={() => {
                  remove(f.key);
                  announce(`${f.file.name} removed`);
                  // The pressed button goes with the file: back to the drop box.
                  input.current?.focus();
                }}
              >
                <X aria-hidden="true" className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-0 flex-1">
            <Field id="create-link" label="Add a link (optional)">
              <Input
                id="create-link"
                name="link_draft"
                type="url"
                inputMode="url"
                placeholder="https://"
                maxLength={2000}
                value={draftLink}
                onChange={(e) => setDraftLink(e.currentTarget.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    if (draftLink.trim()) addLink();
                  }
                }}
              />
            </Field>
          </div>
          <Button
            type="button"
            variant="secondary"
            onClick={() => {
              if (!draftLink.trim()) return;
              addLink();
              announce("Link added");
              // The box empties: focus stays where the next link is typed.
              document.getElementById("create-link")?.focus();
            }}
            aria-disabled={!draftLink.trim() || undefined}
          >
            Add link
          </Button>
        </div>
        {links.length > 0 ? (
          <ul className="mos-chips" aria-label="Links you added">
            {links.map((l) => (
              <li key={l} className="mos-chip wrap-anywhere" data-on="">
                <Link2 className="size-4 shrink-0" aria-hidden="true" />
                <span className="min-w-0 wrap-anywhere">{l}</span>
                <button
                  type="button"
                  className="mos-chip-remove"
                  aria-label={`Remove ${l}`}
                  onClick={() => {
                    setLinks((x) => x.filter((y) => y !== l));
                    announce(`${l} removed`);
                    document.getElementById("create-link")?.focus();
                  }}
                >
                  <X aria-hidden="true" className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      <PromptBox
        purpose={make}
        id="create-words"
        name="words"
        label="What do you want?"
        hint={
          make === "post"
            ? "Say what the post is about and anything it must say. A price, a discount or another number must already be one of your approved statements."
            : make === "picture"
              ? "Say what the picture shows. Your pictures above are kept as they are in it."
              : "Say what happens in the video. It starts from your first JPEG or PNG picture, if you added one."
        }
        maxLength={maxWordsFor(make)}
        rows={4}
        required
        value={words}
        onChange={setWords}
        links={every}
        pictures={pictures}
        videos={videos}
      />

      {make === "post" && covering && inspirationTitle ? (
        <p className="text-[0.8125rem] text-fg-muted wrap-anywhere" data-testid="make-from">
          From your inspiration: <span className="font-medium text-fg">{inspirationTitle}</span>
        </p>
      ) : null}
      {make !== "video" && videos > 0 ? (
        <p className="text-[0.8125rem] text-fg-muted" data-testid="videos-kept">
          {make === "post" ? "A post covers your words, links and pictures" : "A picture follows your pictures only"}. Your{" "}
          {videos === 1 ? "video goes" : "videos go"} to your media library.
        </p>
      ) : null}

      {list.length > 0 ? (
        <div className="mos-create-effort">
          {/* One model is no choice: it is only named, with what it costs, below. */}
          {list.length > 1 ? (
            <OptionTiles
            name="model_choice"
            legend="How much effort"
            options={list.map((m) => ({
              value: m.key,
              label: m.label,
              hint: modelLine(m),
            }))}
            value={model ?? ""}
            onValueChange={(v) => setModel(v)}
          />
          ) : null}
          {chosen ? (
            <p className="text-[0.8125rem] text-fg-muted" data-testid="model-quality">
              <span className="font-medium text-fg">What to expect:</span> {chosen.quality}{" "}
              {chosen.models.length > 0 ? <>Made with {chosen.models.join(", then ")}.</> : null}
            </p>
          ) : null}
        </div>
      ) : null}

      {make === "picture" ? (
        <Field id="create-shape" label="Shape">
          <Select id="create-shape" name="aspect_ratio" defaultValue="1:1">
            {PICTURE_SHAPES.map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </Select>
        </Field>
      ) : null}
      {make === "video" ? (
        <div className="grid grid-cols-2 gap-3">
          <Field id="create-vshape" label="Shape">
            <Select id="create-vshape" name="aspect_ratio" defaultValue="9:16">
              {VIDEO_SHAPES.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </Select>
          </Field>
          <Field id="create-seconds" label="Length">
            <Select id="create-seconds" name="seconds" value={String(seconds)} onChange={(e) => setSeconds(Number(e.currentTarget.value))}>
              <option value="5">5 seconds</option>
              <option value="9">9 seconds</option>
            </Select>
          </Field>
        </div>
      ) : null}
      {make === "video" && videos > 0 && !start ? (
        <p className="text-[0.8125rem] text-fg-muted">
          Your videos go to your media library. A new video starts from a picture, so add a JPEG or PNG to start from one.
        </p>
      ) : null}

      {make === "post" ? (
        goals.length === 0 ? (
          <InlineAlert tone="info" title="Set a goal first">
            Every post works toward one of your goals.{" "}
            {goalsHref ? (
              <Link
                className="text-accent hover:underline"
                href={goalsLink(goalsHref, words)}
              >
                Set your first goal
              </Link>
            ) : null}
            {goalsHref ? ", and what you typed here is kept for when you come back." : null}
          </InlineAlert>
        ) : (
          <Disclosure label="Where and when" openLabel="Hide where and when" keepMounted>
            <div className="flex flex-col gap-3">
              <Field id="create-placement" label="Where does it go?">
                <Select id="create-placement" name="placement" defaultValue={channels[0]?.value}>
                  {[...new Set(channels.map((c) => c.group))].map((g) => (
                    <optgroup key={g} label={g}>
                      {channels
                        .filter((c) => c.group === g)
                        .map((c) => (
                          <option key={c.value} value={c.value}>
                            {c.label}
                          </option>
                        ))}
                    </optgroup>
                  ))}
                </Select>
              </Field>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Field id="create-date" label="Day">
                  <Input id="create-date" name="date" type="date" defaultValue={day} />
                </Field>
                <Field id="create-time" label="Time">
                  <Input id="create-time" name="time" type="time" defaultValue="10:00" />
                </Field>
              </div>
              <Field id="create-goal" label="Which goal is it for?">
                <Select id="create-goal" name="objective_id" defaultValue={goals[0]?.id}>
                  {goals.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.name}
                    </option>
                  ))}
                </Select>
              </Field>
            </div>
          </Disclosure>
        )
      ) : null}

      {inspirationId && covering && make === "post" ? <input type="hidden" name="inspiration_ids" value={inspirationId} /> : null}
      {files.length > 0 ? (
        <label className="flex items-start gap-2 text-[0.8125rem]">
          <input type="checkbox" name="ours" />
          <span>These files are our own (or we have the right to post them), so they can go out in posts.</span>
        </label>
      ) : null}

      {restored && !error && !done ? <InlineAlert tone="info" title={restored} /> : null}
      {problem ? <InlineAlert tone="warning" title={problem} /> : null}
      {error ? <InlineAlert tone="danger" title={error} /> : null}
      {done ? (
        <InlineAlert tone="success" title={done}>
          {made ? (
            <Link className="font-medium text-accent hover:underline" href={made.href}>
              {made.label}
            </Link>
          ) : null}
        </InlineAlert>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="submit"
          disabled={!hydrated || busy !== null || problem !== null || (make === "post" && goals.length === 0)}
          aria-busy={!hydrated || busy !== null}
        >
          {busy ?? (make === "post" ? "Make it for me" : make === "picture" ? "Make the picture" : "Make the video")}
        </Button>
        {chosen ? (
          <span className="text-[0.8125rem] text-fg-muted">
            Uses {creditsFor(chosen, seconds).toLocaleString("en-IN")} credits
            {chosen.credits_per === "picture" ? "" : ` for ${seconds} seconds`}.
          </span>
        ) : null}
      </div>
    </form>
  );
}

"use client";

import { Badge, Button, Card, Field, InlineAlert, Input } from "@mos/ui";
import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Check, Plus, Sparkles } from "lucide-react";
import { type ReactNode, useActionState, useEffect, useRef, useState } from "react";

import { IMAGE_TYPES, IN_PROGRESS, type ImageType, imageType, UPLOAD_UNREACHABLE } from "@/lib/assets";
import { formatNanos } from "@/lib/costs";
import { ownFields } from "@/lib/form-fields";
import { onArrival, recoverFrom, somethingKept, takeTyped, useRefreshKeep } from "@/lib/form-recover";
import { formIdentity, restoredNote, type ResumeEntry, type ResumeReason, wasReloaded } from "@/lib/form-resume";
import { pressedEarly } from "@/lib/pressed-early";
import {
  type Look,
  SHAPE_LABEL,
  SHAPE_OUTLINE,
  type Shape,
  aboutOf,
  lookPrice,
  costLine,
} from "@/lib/photo-shoot";
import { useHydrated } from "@/lib/use-hydrated";

import type { PictureResult } from "./actions";
import { type Goal, type PlanPost, PostFromPicture } from "./post-from-picture";
import { type MakeVideo, VideoFromPicture } from "./video-from-picture";

/** The photo shoot's form, for what is kept while the page signs in again. */
const PHOTO_SHOOT_IDENTITY = formIdentity("photo-shoot", []);

interface Photo {
  versionId: string;
  title: string;
}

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
  /** The stored file a new one turned out to be (a photo already in the library). */
  kept: (versionId: string) => Promise<{ assetId: string; versionId: string } | null>;
  status: (versionId: string) => Promise<string>;
  /** Why the checks refused a photo, in words. */
  refusal?: (versionId: string) => Promise<string | null>;
  /** A photo that never reached storage: the empty upload is taken back. */
  cancel?: (versionId: string) => Promise<void>;
  own: (assetId: string) => Promise<string | null>;
  make: (request: {
    sourceVersionId: string;
    look: Look["key"];
    shape: Shape;
    colour: string | null;
    /** The picture's name, from what the person said the photo shows, when they typed it. */
    title?: string;
  }) => Promise<PictureResult>;
  plan: PlanPost;
  video: MakeVideo;
}

interface Picture {
  look: Look;
  result: PictureResult;
  /** The checks finished and the picture can be shown. */
  ready: boolean;
  /** The shape it was made in. */
  shape: Shape;
}

/** "9:16" as a CSS aspect ratio ("9 / 16"). */
const shapeRatio = (shape: Shape) => shape.replace(":", " / ");

const REFUSED: Record<string, string> = {
  rejected: "This file could not be read as a photo. Try another one.",
  quarantined: "This file failed the virus check and was deleted.",
  failed: "The photo could not be checked. Try again in a moment.",
};

/** Waits until a new file's checks end; the last status seen. */
async function checked(status: (versionId: string) => Promise<string>, versionId: string): Promise<string> {
  let seen = "verifying";
  for (let i = 0; i < 60 && IN_PROGRESS.has(seen); i++) {
    await new Promise((r) => setTimeout(r, i < 5 ? 500 : 2000));
    seen = await status(versionId);
  }
  return seen;
}

/** A step's heading: its number in a round badge, then its name. */
function StepTitle({ n, children }: { n: number; children: ReactNode }) {
  return (
    <h2 className="flex items-center gap-2.5 text-[1.0625rem] font-semibold tracking-tight">
      <span className="grid size-7 place-items-center rounded-full bg-accent text-[0.8125rem] font-semibold text-accent-fg">
        {n}
      </span>
      {children}
    </h2>
  );
}

/** One photo to start from, as a small picture tile that works as a radio button. */
function PhotoChoice({
  name,
  checked,
  onChoose,
  children,
}: {
  name: string;
  checked: boolean;
  onChoose: () => void;
  children: ReactNode;
}) {
  return (
    <label className="flex w-20 flex-none cursor-pointer flex-col gap-1.5 text-center text-[0.75rem]">
      <input type="radio" name="photo-picked" className="peer sr-only" checked={checked} onChange={onChoose} />
      <span className="relative block size-20 overflow-hidden rounded-2xl border border-border shadow-sm transition peer-checked:border-accent peer-checked:ring-2 peer-checked:ring-accent/50 peer-focus-visible:ring-2 peer-focus-visible:ring-accent">
        {children}
      </span>
      <span className="line-clamp-2 leading-tight">{name}</span>
    </label>
  );
}

/**
 * One photo in, studio pictures out: the person takes or picks a photo, says it is theirs,
 * chooses looks and a shape, and each picture appears as it is made. The product is cut
 * out once and never redrawn; only what is around it changes.
 */
export function PhotoShoot({
  looks,
  shapes,
  currency,
  cutoutNanos,
  videoNanos,
  videoSeconds,
  photos,
  maxBytes,
  assetsBase,
  studioBase,
  goalsHref,
  goals,
  actions,
}: {
  looks: Look[];
  shapes: Shape[];
  currency: string;
  cutoutNanos: number;
  /** What a short video from a picture costs; null where video is not turned on. */
  videoNanos: number | null;
  videoSeconds: number;
  photos: Photo[];
  maxBytes: number;
  assetsBase: string;
  studioBase: string;
  goalsHref: string;
  goals: Goal[];
  actions: Actions;
}) {
  const router = useRouter();
  const [picked, setPicked] = useState("");
  const [chosen, setChosen] = useState<ReadonlySet<string>>(new Set(["white"]));
  const [shape, setShape] = useState<Shape>(shapes[0] ?? "1:1");
  const [colour, setColour] = useState("#0f766e");
  const [step, setStep] = useState<string | null>(null);
  const hydrated = useHydrated();
  const [error, setError] = useState<string | null>(null);
  const [pictures, setPictures] = useState<Picture[]>([]);
  const [preview, setPreview] = useState<string | null>(null);
  // A press before the page is ready posts to the server (nothing lands in the address) and
  // says so; the button waits for the page, so it rarely comes to that.
  const [early, earlyAction] = useActionState(pressedEarly, null);
  const formRef = useRef<HTMLFormElement>(null);
  const [restored, setRestored] = useState<string | null>(null);
  // The person has pressed or typed something on the form since it showed.
  const touched = useRef(false);
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const here = search ? `${pathname}?${search}` : pathname;

  /** What the form holds now, for the web server to keep while the page signs in again or reloads. */
  function entryOf(reason: ResumeReason): ResumeEntry | null {
    const form = formRef.current;
    if (!form) return null;
    const title = String(new FormData(form).get("title") ?? "");
    const file = form.querySelector<HTMLInputElement>('input[type="file"]');
    return {
      reason,
      path: pathname,
      identity: PHOTO_SHOOT_IDENTITY,
      fields: [
        ["picked", picked],
        ["shape", shape],
        ["colour", colour],
        ["title", title],
        ...[...chosen].map((k): [string, string] => ["look", k]),
      ],
      ...(!picked && (file?.files?.length ?? 0) > 0 ? { files: true } : {}),
      at: Date.now(),
    };
  }

  // The choices and the name typed come back after a Refresh too (lib/form-resume.ts
  // `refresh`), until the pictures are made; a new photo's file cannot be kept, so the note
  // asks for it again.
  const backYet = useRef(false);
  const [shotWith, setShotWith] = useState<string | null>(null);
  const firstChoices = useRef<string | null>(null);
  const choicesNow = () => {
    const title = formRef.current ? String(new FormData(formRef.current).get("title") ?? "") : "";
    const file = formRef.current?.querySelector<HTMLInputElement>('input[type="file"]');
    return JSON.stringify([picked, shape, colour, [...chosen].sort(), title, file?.files?.length ?? 0]);
  };
  const refreshKeep = useRefreshKeep({
    unsaved: () => {
      const now = choicesNow();
      return now !== firstChoices.current && now !== shotWith;
    },
    entry: () => entryOf("refresh"),
    where: () => ({ path: pathname, identity: PHOTO_SHOOT_IDENTITY }),
    ready: () => backYet.current,
  });
  useEffect(() => {
    firstChoices.current ??= choicesNow();
    refreshKeep.changed();
    // `choicesNow` reads the form as it is now.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [picked, shape, colour, chosen, shotWith, refreshKeep]);

  // Back after signing in again, an app update or a Refresh: the choices come back, once, and
  // only when nothing was pressed or typed since the page came back (r6-03, r6-01).
  useEffect(() => {
    if (!somethingKept() || !onArrival()) {
      backYet.current = true;
      return;
    }
    let live = true;
    void takeTyped(pathname, PHOTO_SHOOT_IDENTITY, wasReloaded()).then((entry) => {
      backYet.current = true;
      const form = formRef.current;
      if (!live || !entry || !form || touched.current || entry.reason === "early") return;
      const value = (name: string) => entry.fields.find(([n]) => n === name)?.[1];
      const kept = value("picked");
      if (kept && photos.some((p) => p.versionId === kept)) setPicked(kept);
      const keptShape = value("shape");
      if (keptShape && shapes.includes(keptShape as Shape)) setShape(keptShape as Shape);
      const keptColour = value("colour");
      if (keptColour && /^#[0-9a-f]{6}$/i.test(keptColour)) setColour(keptColour);
      const looksKept = entry.fields.filter(([n]) => n === "look").map(([, v]) => v).filter((k) => looks.some((l) => l.key === k));
      if (looksKept.length) setChosen(new Set(looksKept));
      const title = form.elements.namedItem("title");
      if (title instanceof HTMLInputElement && !title.value) title.value = value("title") ?? "";
      setRestored(restoredNote(entry.reason, { files: entry.files === true }));
      if (entry.reason === "refresh") window.setTimeout(() => refreshKeep.changed(), 0);
    });
    return () => {
      live = false;
    };
    // Once, when the form first shows.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function toggle(key: string) {
    const next = new Set(chosen);
    if (!next.delete(key)) next.add(key);
    setChosen(next);
  }

  /** The stored photo to work from: the one picked, or the new file once uploaded,
   * checked and marked as the business's own. */
  async function source(data: FormData): Promise<string | null> {
    if (picked) return picked;
    const file = data.get("file");
    if (!(file instanceof File) || file.size === 0) return fail("Take or choose a photo first.");
    const type = imageType(file);
    if (!type) return fail("Use a JPEG, PNG or WebP photo.");
    if (file.size > maxBytes) return fail("The photo is larger than the upload limit.");
    if (data.get("own") !== "on") return fail("Tick the box to say this is your own photo.");
    setStep("Uploading your photo…");
    const ticket = await actions.start({
      title: String(data.get("title") || "").trim().slice(0, 200) || file.name.slice(0, 200),
      kind: "image",
      filename: file.name.slice(0, 255),
      contentType: type,
      size: file.size,
      tags: ["product-photo"],
    });
    if (!ticket.ok) return fail(ticket.error);
    const body = new FormData();
    for (const [k, v] of Object.entries(ticket.fields)) body.append(k, v);
    body.append("file", file);
    const sent = await fetch(ticket.url, { method: "POST", body }).catch(() => null);
    if (!sent?.ok) {
      await actions.cancel?.(ticket.versionId).catch(() => undefined);
      return fail("The photo could not be sent. Check your connection and try again.");
    }
    const problem = await actions.complete(ticket.versionId);
    if (problem) {
      await actions.cancel?.(ticket.versionId).catch(() => undefined);
      return fail(problem);
    }
    setStep("Checking your photo…");
    const status = await checked(actions.status, ticket.versionId);
    if (status === "rejected") {
      // Why, when the checks say (too big, not really a picture).
      const why = await actions.refusal?.(ticket.versionId).catch(() => null);
      if (why) return fail(why);
    }
    if (status !== "stored" && status !== "duplicate")
      return fail(REFUSED[status] ?? "The photo is still being checked. Try again in a moment.");
    // A photo already in the library is used from there, as the Studio's creation box does.
    const kept = await actions.kept(ticket.versionId);
    if (!kept) return fail("The photo could not be checked. Try again in a moment.");
    const owned = await actions.own(kept.assetId);
    if (owned) return fail(owned);
    return kept.versionId;
  }

  function fail(message: string): null {
    setError(message);
    setStep(null);
    return null;
  }

  async function submit(form: HTMLFormElement) {
    setRestored(null);
    try {
      await shoot(form);
    } catch (error) {
      // The sign-in ended or the app was updated: the choices are kept, the page signs in
      // again or reloads, and they come back (lib/form-recover.ts, as in ActionForm). Anything
      // else: the server could not be reached; the step ends, so the button comes back.
      try {
        fail((await recoverFrom(error, { entryOf, here })) ?? UPLOAD_UNREACHABLE);
      } catch {
        fail(UPLOAD_UNREACHABLE);
      }
    }
  }

  async function shoot(form: HTMLFormElement) {
    if (chosen.size === 0) return void fail("Choose at least one look.");
    setError(null);
    setPictures([]);
    const fields = ownFields(new FormData(form));
    // The name typed for a new photo names the pictures made from it, also when the same
    // photo was uploaded before under another name (the earlier copy is the one kept).
    const about = picked ? undefined : String(fields.get("title") || "").trim().slice(0, 150) || undefined;
    // On its way: a Refresh from here on does not bring these choices back.
    refreshKeep.forget();
    const versionId = await source(fields);
    if (!versionId) return refreshKeep.changed();
    if (!picked) {
      // The new photo is in the library now: work from it if the person goes again.
      form.reset();
      setPreview(null);
      router.refresh();
    }
    const made: Picture[] = [];
    // One at a time: the first cuts the product out, the rest reuse it.
    for (const look of looks.filter((l) => chosen.has(l.key))) {
      setStep(`Making “${look.label}”…`);
      const result = await actions.make({
        sourceVersionId: versionId,
        look: look.key,
        shape,
        colour,
        title: about ? `${about} · ${look.label}` : undefined,
      });
      const picture: Picture = { look, result, ready: false, shape };
      made.push(picture);
      setPictures([...made]);
      if (result.ok) {
        picture.ready = (await checked(actions.status, result.versionId)) === "stored";
        setPictures([...made]);
      }
    }
    setStep(null);
    // Made: these choices are no longer waiting to be used.
    setShotWith(choicesNow());
  }

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 xl:grid-cols-[26rem_minmax(0,1fr)]">
      <form
        ref={formRef}
        className="flex flex-col gap-6"
        action={earlyAction}
        onPointerDown={() => (touched.current = true)}
        onInput={() => refreshKeep.changed()}
        onChange={() => refreshKeep.changed()}
        onKeyDown={() => (touched.current = true)}
        onSubmit={(e) => {
          e.preventDefault();
          void submit(e.currentTarget);
        }}
      >
        <Card className="flex flex-col gap-4 rounded-[22px]">
          <StepTitle n={1}>Your photo</StepTitle>
          {photos.length ? (
            <div role="radiogroup" aria-label="Photo" className="-mx-2 -mt-2 flex flex-wrap gap-3 px-2 pb-2 pt-2">
              <PhotoChoice name="A new photo" checked={picked === ""} onChoose={() => setPicked("")}>
                <span className="grid h-full place-items-center bg-accent/10 text-accent">
                  <Plus aria-hidden="true" className="size-6" />
                </span>
              </PhotoChoice>
              {photos.map((p) => (
                <PhotoChoice
                  key={p.versionId}
                  name={p.title}
                  checked={picked === p.versionId}
                  onChoose={() => setPicked(p.versionId)}
                >
                  <Image
                    src={`${assetsBase}/versions/${p.versionId}/file`}
                    alt=""
                    fill
                    unoptimized
                    sizes="5rem"
                    className="object-cover"
                  />
                </PhotoChoice>
              ))}
            </div>
          ) : null}
          {picked ? null : (
            <>
              <label
                htmlFor="photo-file"
                className="relative flex cursor-pointer flex-col items-center gap-2 overflow-hidden rounded-[22px] border-2 border-dashed border-border bg-surface-muted/60 px-4 py-6 text-center transition hover:border-accent hover:bg-accent/5 has-[:focus-visible]:border-accent"
              >
                {preview ? (
                  <span className="relative block size-36 overflow-hidden rounded-2xl shadow-md">
                    <Image src={preview} alt="" fill unoptimized sizes="9rem" className="object-cover" />
                  </span>
                ) : (
                  <Image src="/art/icons/smartphone.webp" alt="" width={88} height={88} className="drop-shadow-lg" />
                )}
                <span className="text-[0.9375rem] font-semibold">Take or choose a photo</span>
                <span className="text-[0.75rem] text-fg-muted">
                  One product, in good light. JPEG, PNG or WebP, up to {Math.round(maxBytes / 1024 / 1024)} MB.
                </span>
                <input
                  id="photo-file"
                  name="file"
                  type="file"
                  accept={IMAGE_TYPES.join(",")}
                  className="sr-only"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    setPreview((old) => {
                      if (old) URL.revokeObjectURL(old);
                      return file ? URL.createObjectURL(file) : null;
                    });
                  }}
                />
              </label>
              <Field id="photo-title" label="What is it?" hint="For example: Mango pickle, 500 g jar.">
                <Input id="photo-title" name="title" maxLength={200} />
              </Field>
              <label className="flex items-start gap-2.5 text-[0.8125rem]">
                <input type="checkbox" name="own" className="mt-0.5 size-4 accent-[var(--color-accent)]" />
                <span>This is my own photo, and I may use it in my marketing.</span>
              </label>
            </>
          )}
        </Card>
        <Card className="flex flex-col gap-4 rounded-[22px]">
          <StepTitle n={2}>Choose looks</StepTitle>
          <p className="text-[0.8125rem] text-fg-muted">
            Your product is never redrawn. Only what is around it changes.
          </p>
          <ul className="grid grid-cols-3 gap-3" aria-label="Looks">
            {looks.map((look) => (
              <li key={look.key}>
                <label className="group relative flex h-full cursor-pointer flex-col overflow-hidden rounded-2xl border border-border bg-surface text-[0.8125rem] shadow-sm transition hover:-translate-y-0.5 hover:shadow-md has-[:checked]:border-accent has-[:checked]:ring-2 has-[:checked]:ring-accent/40 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent">
                  <input
                    type="checkbox"
                    className="peer sr-only"
                    checked={chosen.has(look.key)}
                    onChange={() => toggle(look.key)}
                  />
                  <span
                    aria-hidden="true"
                    className="photo-look"
                    data-look={look.key}
                    style={look.key === "colour" ? { background: colour } : undefined}
                  >
                    <span className="photo-look-product" />
                  </span>
                  <span
                    aria-hidden="true"
                    className="absolute right-1.5 top-1.5 hidden size-5 place-items-center rounded-full bg-accent text-accent-fg shadow peer-checked:grid"
                  >
                    <Check className="size-3.5" />
                  </span>
                  <span className="flex flex-col gap-0.5 px-2.5 py-2">
                    <span className="font-medium leading-tight">{look.label}</span>
                    <span className={look.cost_nanos ? "text-fg-muted" : "font-medium text-success"}>
                      {lookPrice(look, currency)}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          {chosen.has("colour") ? (
            <Field id="photo-colour" label="Your colour">
              <input
                id="photo-colour"
                type="color"
                value={colour}
                onChange={(e) => setColour(e.target.value)}
                className="h-10 w-20 cursor-pointer rounded-xl border border-border bg-surface"
              />
            </Field>
          ) : null}
          <div role="radiogroup" aria-label="Shape" className="grid grid-cols-3 gap-3">
            {shapes.map((s) => (
              <label
                key={s}
                className="flex cursor-pointer flex-col items-center gap-2 rounded-2xl border border-border bg-surface px-2 py-3 text-center text-[0.75rem] shadow-sm transition hover:shadow-md has-[:checked]:border-accent has-[:checked]:bg-accent/5 has-[:checked]:ring-2 has-[:checked]:ring-accent/40 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent"
              >
                <input
                  type="radio"
                  name="shape"
                  className="sr-only"
                  checked={shape === s}
                  onChange={() => setShape(s)}
                />
                <span className="grid h-9 place-items-center" aria-hidden="true">
                  <span className="rounded-[5px] border-2 border-current opacity-70" style={SHAPE_OUTLINE[s]} />
                </span>
                <span className="font-medium leading-tight">{SHAPE_LABEL[s]}</span>
                <span className="text-fg-muted">{s}</span>
              </label>
            ))}
          </div>
          <p className="text-[0.8125rem] text-fg-muted" data-testid="photo-cost">
            {costLine(looks, chosen, cutoutNanos, currency, picked !== "")}
          </p>
          {restored && !error ? <InlineAlert tone="info" title={restored} /> : null}
          {error ? <InlineAlert tone="danger" title={error} /> : null}
          {early && !error ? <InlineAlert tone="warning" title={early} /> : null}
          <div className="flex items-center gap-3">
            <Button
              type="submit"
              disabled={!hydrated || step !== null || chosen.size === 0}
              aria-busy={!hydrated || step !== null}
              className="rounded-full px-6 py-2.5 text-[0.9375rem]">
              <Sparkles aria-hidden="true" className="mr-1.5 size-4" />
              {step ? "Working…" : "Make pictures"}
            </Button>
            {step ? (
              <p className="text-[0.8125rem] text-fg-muted" role="status">
                {step}
              </p>
            ) : null}
          </div>
        </Card>
      </form>
      <Card className="rounded-[22px]">
        <div className="mb-4">
          <StepTitle n={3}>Your pictures</StepTitle>
        </div>
        {pictures.length === 0 ? (
          <div className="flex flex-col items-center gap-3 px-4 py-14 text-center">
            <Image src="/art/icons/images.webp" alt="" width={112} height={112} className="drop-shadow-xl" />
            <p className="max-w-xs text-[0.875rem] text-fg-muted">
              Your studio pictures appear here, and are saved in your Media library.
            </p>
          </div>
        ) : (
          <ul className="grid gap-5 sm:grid-cols-2 2xl:grid-cols-3">
            {pictures.map(({ look, result, ready, shape: made }) => (
              <li
                key={look.key}
                data-testid="studio-picture"
                className="flex flex-col gap-2.5"
              >
                {result.ok ? (
                  <>
                    {/* The frame takes the picture's own shape, so an upright one has no wide bars. */}
                    <div
                      className="relative overflow-hidden rounded-2xl bg-surface-muted"
                      style={{ aspectRatio: shapeRatio(made) }}
                    >
                      {ready ? (
                        <Image
                          src={`${assetsBase}/versions/${result.versionId}/file`}
                          alt={result.title}
                          fill
                          unoptimized
                          sizes="(min-width: 640px) 33vw, 100vw"
                          className="object-contain"
                        />
                      ) : (
                        <p className="grid h-full place-items-center px-4 text-center text-[0.8125rem] text-fg-muted">
                          Checking the picture…
                        </p>
                      )}
                    </div>
                    <Link className="text-[0.8125rem] font-medium hover:underline" href={`${assetsBase}/${result.assetId}`}>
                      {result.title}
                    </Link>
                    <div>
                      <Badge tone={result.reused ? "neutral" : "success"}>
                        {result.reused
                          ? "Made before: no charge"
                          : result.costNanos
                            ? `Cost ${formatNanos(result.costNanos, result.currency)}`
                            : "Free"}
                      </Badge>
                    </div>
                    {ready ? (
                      <PostFromPicture
                        versionId={result.versionId}
                        about={aboutOf(result.title)}
                        goals={goals}
                        goalsHref={goalsHref}
                        studioBase={studioBase}
                        plan={actions.plan}
                      />
                    ) : null}
                    {ready && videoNanos != null ? (
                      <VideoFromPicture
                        versionId={result.versionId}
                        about={aboutOf(result.title)}
                        costNanos={videoNanos}
                        seconds={videoSeconds}
                        currency={currency}
                        assetsBase={assetsBase}
                        make={actions.video}
                      />
                    ) : null}
                  </>
                ) : (
                  <InlineAlert tone="warning" title={`“${look.label}” was not made`}>
                    {result.error}
                  </InlineAlert>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

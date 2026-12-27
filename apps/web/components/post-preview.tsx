import { Card } from "@mos/ui";
import Image from "next/image";

import { channelLabel } from "@/lib/calendar";
import { initial } from "@/lib/names";
import { type Copy, emailOpening, highlight, type PreviewKind, previewKind, previewParts } from "@/lib/post-preview";

const WHERE: Partial<Record<PreviewKind, string>> = { email: "in an inbox", page: "on your website" };
const FINAL: Partial<Record<PreviewKind, string>> = {
  email: "Each mail app shows it a little differently.",
  page: "Your website's design decides the final look.",
};

function Marked({ text }: { text: string }) {
  return (
    <>
      {highlight(text).map((part, i) =>
        part.marked ? (
          <span key={i} className="text-accent">
            {part.text}
          </span>
        ) : (
          part.text
        ),
      )}
    </>
  );
}

/**
 * The first picture, whole: a frame of the channel's usual shape (square on a picture-first
 * feed such as Instagram) with the picture fitted inside it, so the preview never cuts off
 * part of a picture that the channel would show.
 */
function Media({ sources, count, square = false }: { sources: string[]; count: number; square?: boolean }) {
  if (sources.length === 0) return null;
  return (
    <div className={`relative overflow-hidden bg-surface-muted ${square ? "aspect-square" : "aspect-[4/3]"}`} data-testid="preview-media">
      <Image src={sources[0]!} alt="First picture of the post" fill unoptimized sizes="400px" className="object-contain" />
      {count > 1 ? (
        <span className="absolute right-2 top-2 rounded-full bg-fg/70 px-2 py-0.5 text-[0.6875rem] text-surface">1 of {count}</span>
      ) : null}
    </div>
  );
}

function Author({ name, channel }: { name: string; channel: string }) {
  return (
    <div className="flex items-center gap-2 px-3 pt-3">
      <span
        aria-hidden="true"
        className="flex size-9 shrink-0 items-center justify-center rounded-full bg-accent-soft text-sm font-semibold text-accent"
      >
        {initial(name)}
      </span>
      <span className="min-w-0">
        <span dir="auto" className="block truncate text-sm font-medium">{name}</span>
        <span className="block text-[0.75rem] text-fg-muted">{channelLabel(channel)} · when it goes out</span>
      </span>
    </div>
  );
}

/**
 * Roughly how a channel version will look where it goes out (idea from the Plan and
 * Create review): the approver sees a post, a message or an email, not a list of fields.
 */
export function PostPreview({
  brandName,
  channel,
  format,
  copy,
  media,
}: {
  brandName: string;
  channel: string;
  format: string;
  copy: Copy;
  /** Addresses of the pictures, in order. */
  media: string[];
}) {
  const kind = previewKind(channel, format);
  const parts = previewParts(copy);
  // Plain-text email: the preheader is the first line of the body too (see emailOpening).
  const body = kind === "email" ? emailOpening(typeof copy.preheader === "string" ? copy.preheader : "", parts.body) : parts.body;
  const tags = parts.tags.length ? parts.tags.map((t) => (t.startsWith("#") ? t : `#${t.replaceAll(" ", "")}`)).join(" ") : "";
  const text = (
    <p dir="auto" className="whitespace-pre-line break-words text-sm">
      <Marked text={body} />
      {tags ? (
        <>
          {body ? "\n" : ""}
          <span className="text-accent">{tags}</span>
        </>
      ) : null}
    </p>
  );
  let frame;
  if (kind === "chat") {
    frame = (
      <div className="rounded-lg bg-surface-muted p-4">
        <div className="ml-auto flex max-w-[85%] flex-col gap-1 rounded-lg rounded-tr-sm bg-success/15 p-3 shadow-xs">
          {parts.title ? <p dir="auto" className="text-sm font-semibold">{parts.title}</p> : null}
          {media.length ? (
            <div className="overflow-hidden rounded">
              <Media sources={media} count={media.length} />
            </div>
          ) : null}
          {text}
          {parts.footer ? <p dir="auto" className="text-[0.75rem] text-fg-muted">{parts.footer}</p> : null}
          {parts.buttons.map((b) => (
            <span key={b} dir="auto" className="mt-1 rounded border border-border bg-surface py-1.5 text-center text-sm text-accent">
              {b}
            </span>
          ))}
        </div>
      </div>
    );
  } else if (kind === "email") {
    frame = (
      <div className="overflow-hidden rounded-lg">
        <div className="border-b border-border px-4 py-3">
          <p className="text-[0.75rem] text-fg-muted">From {brandName}</p>
          <p dir="auto" className="font-medium">{parts.title || "No subject yet"}</p>
          {parts.footer ? <p dir="auto" className="truncate text-[0.8125rem] text-fg-muted">{parts.footer}</p> : null}
        </div>
        <div className="px-4 py-3">{text}</div>
      </div>
    );
  } else if (kind === "page" || kind === "video") {
    frame = (
      <div className="overflow-hidden rounded-lg">
        {kind === "video" && media.length === 0 ? (
          <div className="flex aspect-video items-center justify-center bg-surface-muted text-[0.8125rem] text-fg-muted">Video</div>
        ) : (
          <Media sources={media} count={media.length} />
        )}
        <div className="flex flex-col gap-2 px-4 py-3">
          {parts.title ? <p dir="auto" className="text-lg font-semibold leading-snug">{parts.title}</p> : null}
          {kind === "video" ? <p className="text-[0.75rem] text-fg-muted">{brandName}</p> : null}
          {text}
        </div>
      </div>
    );
  } else if (kind === "thread") {
    const posts = parts.posts.length ? parts.posts : [parts.body];
    frame = (
      <ol className="flex flex-col divide-y divide-border">
        {posts.map((post, i) => (
          <li key={i} className="py-3 first:pt-0">
            <Author name={brandName} channel={channel} />
            <p dir="auto" className="whitespace-pre-line break-words px-3 pt-2 text-sm">
              <Marked text={post} />
            </p>
            <p className="px-3 pt-1 text-[0.75rem] text-fg-muted">
              {i + 1} of {posts.length}
            </p>
          </li>
        ))}
      </ol>
    );
  } else {
    frame = (
      <div className="overflow-hidden rounded-lg pb-3">
        <Author name={brandName} channel={channel} />
        {kind === "media_first" ? (
          <>
            <div className="mt-3">
              <Media sources={media} count={media.length} square />
            </div>
            <div className="px-3 pt-3">
              {parts.title ? <p dir="auto" className="text-sm font-semibold">{parts.title}</p> : null}
              {text}
            </div>
          </>
        ) : (
          <>
            <div className="px-3 py-3">
              {parts.title ? <p dir="auto" className="text-sm font-semibold">{parts.title}</p> : null}
              {text}
            </div>
            <Media sources={media} count={media.length} />
          </>
        )}
      </div>
    );
  }
  return (
    <Card className="flex flex-col gap-3" data-testid="post-preview" role="region" aria-labelledby="post-preview-title">
      <div>
        <h2 id="post-preview-title" className="font-medium">
          Preview
        </h2>
        <p className="text-[0.8125rem] text-fg-muted">
          Roughly how it will read {WHERE[kind] ?? `on ${channelLabel(channel)}`}. {FINAL[kind] ?? `${channelLabel(channel)} decides the final look.`}
        </p>
      </div>
      <div className="mx-auto w-full max-w-md">{frame}</div>
    </Card>
  );
}

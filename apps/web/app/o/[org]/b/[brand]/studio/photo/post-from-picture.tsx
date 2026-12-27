"use client";

import { Button, Field, InlineAlert, Select } from "@mos/ui";
import Link from "next/link";
import { PenLine } from "lucide-react";
import { usePathname, useSearchParams } from "next/navigation";
import { useActionState, useState } from "react";

import { ChannelLogo } from "@/components/channel-logo";
import { PromptBox } from "@/components/prompt-box";
import { ownFields } from "@/lib/form-fields";
import { recoverFrom } from "@/lib/form-recover";
import { isSignInAgain, redirectTarget } from "@/lib/form-resume";
import { POST_PLACES } from "@/lib/photo-shoot";
import { pressedEarly } from "@/lib/pressed-early";
import { NOT_REACHED, staleMessage } from "@/lib/recovery";
import { useHydrated } from "@/lib/use-hydrated";

import type { PostResult } from "./actions";

export interface Goal {
  id: string;
  name: string;
}

export type PlanPost = (request: {
  versionId: string;
  about: string;
  say: string;
  place: string;
  objectiveId: string;
}) => Promise<PostResult>;

/**
 * Under one studio picture: plan a post that shows it. The plan goes for approval; your AI
 * team writes the caption after that, and people approve the words before anything goes out.
 */
export function PostFromPicture({
  versionId,
  about,
  goals,
  goalsHref,
  studioBase,
  plan,
}: {
  versionId: string;
  about: string;
  goals: Goal[];
  goalsHref: string;
  studioBase: string;
  plan: PlanPost;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const hydrated = useHydrated();
  const [done, setDone] = useState<PostResult | null>(null);
  const id = `post-${versionId}`;
  // The form opens only from a button, so the page is ready by then; it still names an action
  // so that no press can turn into a plain GET with the words in the address.
  const [early, earlyAction] = useActionState(pressedEarly, null);
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const here = search ? `${pathname}?${search}` : pathname;

  if (done?.ok) {
    return (
      <InlineAlert tone="success" title="Post planned">
        Your AI team writes the caption once the plan is approved. Nothing goes out before you approve the
        words too.{" "}
        {done.briefId ? (
          <Link className="text-accent hover:underline" href={`${studioBase}/briefs/${done.briefId}`}>
            See the plan
          </Link>
        ) : null}
      </InlineAlert>
    );
  }
  if (!open) {
    return (
      <div>
        <Button type="button" variant="secondary" size="sm" className="rounded-full" onClick={() => setOpen(true)}>
          <PenLine aria-hidden="true" className="mr-1.5 size-3.5" />
          Write a post for it
        </Button>
      </div>
    );
  }
  if (goals.length === 0) {
    return (
      <InlineAlert tone="info" title="Set a goal first">
        Every post works toward one of your goals.{" "}
        <Link className="text-accent hover:underline" href={goalsHref}>
          Add a goal
        </Link>
      </InlineAlert>
    );
  }
  return (
    <form
      className="flex flex-col gap-3 border-t border-border pt-3"
      data-testid="post-from-picture"
      action={earlyAction}
      onSubmit={(e) => {
        e.preventDefault();
        const data = ownFields(new FormData(e.currentTarget));
        setBusy(true);
        void plan({
          versionId,
          about,
          say: String(data.get("say") ?? ""),
          place: String(data.get("place") ?? ""),
          objectiveId: String(data.get("goal") ?? ""),
        })
          .then(setDone)
          .catch(async (error: unknown) => {
            // The sign-in ended: sign in again with the whole page, as ActionForm does (r6-03);
            // inside this page the sign-in screen cannot work. The picture was made on this
            // page only; it is in the media library when the person comes back, but this
            // form is not, so nothing is kept for it.
            const said = isSignInAgain(redirectTarget(error)) ? await recoverFrom(error, { entryOf: () => null, here }) : null;
            // A page left open across an app update reloads into the new one; anything else is said.
            setDone({ ok: false, error: said ?? staleMessage(error) ?? NOT_REACHED });
          })
          .finally(() => setBusy(false));
      }}
    >
      <fieldset>
        <legend className="mb-1.5 text-[0.8125rem] font-medium">Where does it go?</legend>
        <div className="grid grid-cols-2 gap-2">
          {POST_PLACES.map((p, i) => (
            <label
              key={p.key}
              className="flex cursor-pointer items-center gap-2 rounded-xl border border-border bg-surface px-2.5 py-2 text-[0.8125rem] shadow-sm transition hover:shadow-md has-[:checked]:border-accent has-[:checked]:bg-accent/5 has-[:checked]:ring-2 has-[:checked]:ring-accent/40 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent"
            >
              <input type="radio" name="place" value={p.key} defaultChecked={i === 0} className="sr-only" />
              <ChannelLogo channel={p.key.split("/")[0] ?? ""} size={20} />
              <span className="font-medium leading-tight">{p.label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <PromptBox
        purpose="post"
        id={`${id}-say`}
        name="say"
        label="Anything to say? (optional)"
        hint="For example: Fresh batch this week."
        maxLength={1000}
        rows={2}
        pictures={1}
      />
      <Field id={`${id}-goal`} label="Which goal is it for?">
        <Select id={`${id}-goal`} name="goal" defaultValue={goals[0]?.id}>
          {goals.map((g) => (
            <option key={g.id} value={g.id}>
              {g.name}
            </option>
          ))}
        </Select>
      </Field>
      {early && !done ? <InlineAlert tone="warning" title={early} /> : null}
      {done && !done.ok ? (
        <InlineAlert tone="warning" title="The post was not planned">
          {done.error}
        </InlineAlert>
      ) : null}
      <div>
        <Button type="submit" size="sm" className="rounded-full" disabled={!hydrated || busy} aria-busy={!hydrated || busy}>
          {busy ? "Planning…" : "Plan the post"}
        </Button>
      </div>
    </form>
  );
}

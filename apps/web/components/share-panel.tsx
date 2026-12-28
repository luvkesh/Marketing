"use client";

import { Button, Field, InlineAlert, Textarea } from "@mos/ui";
import { Share2 } from "lucide-react";
import { useId, useState, useSyncExternalStore } from "react";

import { ChannelTile } from "@/components/channel-logo";
import { SHARE_TARGETS, type ShareChannel, shareAddress, shareWords, withLink } from "@/lib/team-sharing";

const noChange = () => () => undefined;

/**
 * One person sharing one post from their own accounts (Team Megaphone). They may change the
 * words; each button opens that platform's own share screen in a new tab with the words and
 * their link, or copies the words and opens the site where a platform takes no words. They post
 * it there themselves, or close it: nothing is posted for them. `onShare` only counts the press.
 */
export function SharePanel({
  words: suggested,
  link,
  brand,
  onShare,
}: {
  words: string;
  link: string;
  brand: string;
  onShare: (channel: ShareChannel) => Promise<void>;
}) {
  const id = useId();
  const [words, setWords] = useState(suggested);
  const [sayIWorkHere, setSayIWorkHere] = useState(true);
  const [note, setNote] = useState<{ tone: "success" | "warning"; text: string } | null>(null);
  // The phone's share sheet exists only in some browsers; the server never draws its button.
  const canShareSheet = useSyncExternalStore(
    noChange,
    () => typeof navigator.share === "function",
    () => false,
  );

  const posted = shareWords(words, brand, sayIWorkHere);
  const count = (channel: ShareChannel) => {
    void onShare(channel).catch(() => undefined);
  };

  async function copy(text: string): Promise<boolean> {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      return false;
    }
  }

  function open(channel: ShareChannel, how: "open" | "paste", label: string) {
    const address = shareAddress(channel, posted, link);
    if (!address) return;
    // Opened at once, inside the press, so the browser does not block the new tab.
    window.open(address, "_blank", "noopener,noreferrer");
    count(channel);
    if (how === "paste") {
      void copy(withLink(posted, link)).then((ok) =>
        setNote(
          ok
            ? { tone: "success", text: `Words and link copied. Paste them into a new post on ${label}.` }
            : { tone: "warning", text: `Copy the words and link below by hand, then paste them on ${label}.` },
        ),
      );
    } else {
      setNote(null);
    }
  }

  async function shareSheet() {
    count("phone");
    try {
      await navigator.share({ text: posted, url: link });
    } catch {
      // Closing the share sheet is the person's choice, not an error.
    }
  }

  async function copyAll() {
    count("copy");
    const ok = await copy(withLink(posted, link));
    setNote(ok ? { tone: "success", text: "Words and link copied." } : { tone: "warning", text: "Your browser did not allow copying. Select the words below." });
  }

  return (
    <div className="flex flex-col gap-3" data-testid="share-panel">
      <Field id={`${id}-words`} label="Your words" hint="Change them as you like. They go out as you leave them.">
        <Textarea id={`${id}-words`} rows={4} value={words} onChange={(e) => setWords(e.target.value)} maxLength={1500} />
      </Field>
      <label className="flex min-h-11 items-center gap-2 text-sm sm:min-h-0">
        <input type="checkbox" checked={sayIWorkHere} onChange={(e) => setSayIWorkHere(e.target.checked)} className="shrink-0" />
        Say that I work at {brand}
      </label>
      <p className="text-[0.8125rem] text-fg-muted">
        When you post about the place you work, the law in many countries (India&apos;s ASCI code included) expects you to say so.
      </p>
      {canShareSheet ? (
        <Button type="button" onClick={() => void shareSheet()} data-testid="share-sheet">
          <Share2 aria-hidden="true" />
          Share from my phone
        </Button>
      ) : null}
      <div className="grid grid-cols-2 gap-2" role="group" aria-label="Share on">
        {SHARE_TARGETS.map((t) => (
          <Button
            key={t.channel}
            type="button"
            variant="secondary"
            className="justify-start"
            onClick={() => open(t.channel, t.how, t.label)}
            data-testid={`share-${t.channel}`}
            aria-label={t.how === "paste" ? `Copy the words and open ${t.label}` : `Share on ${t.label}`}
          >
            <ChannelTile channel={t.channel} size={18} />
            {t.label}
          </Button>
        ))}
        <Button type="button" variant="secondary" className="col-span-2" onClick={() => void copyAll()} data-testid="share-copy">
          Copy words and link
        </Button>
      </div>
      <p className="text-[0.8125rem] text-fg-muted">
        LinkedIn, Facebook and Instagram take no words from outside, so we copy yours first: paste them into your new post there.
      </p>
      {note ? <InlineAlert compact tone={note.tone} title={note.text} /> : null}
      <p className="text-[0.8125rem] text-fg-muted wrap-anywhere">
        Your own link: <span className="font-medium">{link}</span>. Instagram does not make links in a post&apos;s words clickable,
        so there put it in your bio or a story link.
      </p>
    </div>
  );
}

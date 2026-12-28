import { CircleCheck, Hand, Lightbulb, Send, Timer } from "lucide-react";

import { count } from "@/lib/numbers";

/** Only the fields shown, so both the generated and the page's own types fit. */
type Today = {
  replied: number;
  suggested: number;
  handed_off: number;
  skipped: number;
  median_reply_seconds: { status: string; value?: string | number | null; reason?: string | null };
};

/** First Hello's last 24 hours as figures with icons, plus the typical reply time
 * ("—" with the reason when it is not known: missing is not zero). Comments and reviews
 * pages share it. */
export function FirstHelloToday({ today, testId }: { today: Today; testId: string }) {
  const speed = today.median_reply_seconds;
  return (
    <div className="flex flex-col gap-2" data-testid={testId} aria-label="First Hello in the last 24 hours">
      <span className="mos-figure-label">Last 24 hours</span>
      <div className="mos-figures">
        {(
          [
            ["replied", today.replied, "Replied on its own", Send],
            ["suggested", today.suggested, "Suggested to you", Lightbulb],
            ["handed_off", today.handed_off, "Left to you", Hand],
            ["skipped", today.skipped, "Needed nothing", CircleCheck],
          ] as const
        ).map(([key, n, label, Icon]) => (
          <div key={key} className="mos-figure">
            <span className="mos-figure-label">
              <Icon className="mos-figure-icon" aria-hidden="true" />
              {label}
            </span>
            <span className="mos-figure-value">{count(n)}</span>
            <span className="sr-only">
              {count(n)} {key.replace("_", " ")}
            </span>
          </div>
        ))}
        <div className="mos-figure" data-testid="first-hello-speed">
          <span className="mos-figure-label">
            <Timer className="mos-figure-icon" aria-hidden="true" />
            Typical reply time
          </span>
          {speed.status === "ok" && speed.value !== null ? (
            <span className="mos-figure-value">{replyTime(Number(speed.value))}</span>
          ) : (
            <span className="mos-figure-value text-fg-muted" title={speed.reason ?? "Not known yet"}>
              <span aria-hidden="true">—</span>
              <span className="sr-only">Not known yet{speed.reason ? `: ${speed.reason}` : ""}</span>
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

/** A reply time in plain units: seconds under a minute and a half, minutes under an hour and a half, else hours. */
export function replyTime(seconds: number): string {
  if (seconds < 90) return `${Math.max(1, Math.round(seconds))} s`;
  if (seconds < 90 * 60) return `${Math.round(seconds / 60)} min`;
  return `${Math.round(seconds / 3600)} h`;
}

"use client";


import { Badge, Term } from "@mos/ui";
import { Check, Clock } from "lucide-react";
import { useEffect, useState } from "react";

import { Art } from "@/components/art";
import { type BestTime, bestTimeFor, channelOf, chartSummary, dayBars, hourLabel, progress } from "@/lib/best-time";
import { channelLabel } from "@/lib/calendar";
import { GLOSSARY } from "@/lib/glossary";
import { formatMetric } from "@/lib/metrics";

/** A median rate in the MetricValue envelope; never a zero for a missing one. */
const rate = (v: BestTime["hour_rate"]) => (v.status === "ok" && v.value !== null ? formatMetric(v.value, v.unit, v.currency ?? null) : "—");

/** The day as 24 columns with a bar where posts went out; the suggested hour glows. */
function DayChart({ t }: { t: BestTime }) {
  return (
    <div>
      <div className="bt-chart" role="img" aria-label={chartSummary(t)}>
        {dayBars(t).map((b) => (
          <span key={b.hour} className="bt-slot" title={b.label}>
            <span className="bt-bar" data-kind={b.kind} style={b.kind === "none" ? undefined : { height: `${b.height}%` }} />
          </span>
        ))}
      </div>
      <div className="bt-axis" aria-hidden="true">
        <span>12 am</span>
        <span>6 am</span>
        <span>12 pm</span>
        <span>6 pm</span>
      </div>
    </div>
  );
}

/**
 * Under the channel in the entry form: the time of day this business's own posts on the chosen
 * channel did best at, or how far it is from a first suggestion. It follows the channel chosen
 * in the same form and never fills the time in by itself: the button does, when pressed.
 */
export function BestTimeHint({ times, placementId, timeId }: { times: readonly BestTime[]; placementId: string; timeId: string }) {
  const [channel, setChannel] = useState("");
  const [used, setUsed] = useState(false);
  useEffect(() => {
    const select = document.getElementById(placementId) as HTMLSelectElement | null;
    if (!select) return;
    const read = () => {
      setChannel(channelOf(select.value));
      setUsed(false);
    };
    read();
    // A form reset (after the entry is added) fires no change event: read the select again
    // once the reset has put its value back.
    const form = select.form;
    const onReset = () => window.setTimeout(read, 0);
    select.addEventListener("change", read);
    form?.addEventListener("reset", onReset);
    return () => {
      select.removeEventListener("change", read);
      form?.removeEventListener("reset", onReset);
    };
  }, [placementId]);

  const t = bestTimeFor(times, channel);
  if (!t) return null;
  const name = channelLabel(t.channel);
  const demo = t.data_realm === "demo" && t.posts > 0 ? <Badge tone="warning">Demo data</Badge> : null;

  if (t.status !== "suggested" || t.hour === null || t.time === null) {
    return (
      <section className="bt-card" aria-label={`When your ${name} posts do best`} data-testid="best-time" data-status="none">
        <div className="bt-head">
          <Art name="hourglass" size={76} className="bt-art" />
          <div className="bt-title">
            <p className="bt-eyebrow">Best time · {name}</p>
            <p className="bt-time-plain">No best time for {name} yet.</p>
            <p className="bt-line">{t.reason}</p>
          </div>
        </div>
        <div>
          <div className="bt-progress" role="progressbar" aria-label="Posts with results" aria-valuemin={0} aria-valuemax={t.needed} aria-valuenow={Math.min(t.posts, t.needed)}>
            {t.posts > 0 ? <span style={{ width: `${progress(t)}%` }} /> : null}
          </div>
          <div className="bt-foot mt-2">
            <span>
              <span className="font-semibold text-fg">{t.posts}</span> of {t.needed} posts with results
            </span>
            {demo}
          </div>
        </div>
        {t.hours.length ? <DayChart t={t} /> : null}
      </section>
    );
  }

  const time = t.time;
  const use = () => {
    const input = document.getElementById(timeId) as HTMLInputElement | null;
    if (!input) return;
    input.value = time;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    setUsed(true);
  };
  return (
    <section className="bt-card" aria-label={`When your ${name} posts do best`} data-testid="best-time" data-status="suggested">
      <div className="bt-head">
        <Art name="alarm-clock" size={84} className="bt-art" />
        <div className="bt-title">
          <p className="bt-eyebrow">Best time · {name}</p>
          <p className="bt-time">{hourLabel(t.hour)}</p>
          <p className="bt-line">
            Your {name} posts have done best around {hourLabel(t.hour)}.
          </p>
        </div>
        <button type="button" className="bt-use" data-used={used} onClick={use}>
          {used ? <Check className="size-4" aria-hidden="true" /> : <Clock className="size-4" aria-hidden="true" />}
          {used ? "Time set" : `Use ${hourLabel(t.hour)}`}
        </button>
        <span role="status" className="sr-only">
          {used ? `Time set to ${hourLabel(t.hour)}.` : ""}
        </span>
      </div>
      <DayChart t={t} />
      <div className="bt-stats">
        <div className="bt-stat" data-strong="true">
          <p className="bt-stat-value">{rate(t.hour_rate)}</p>
          <p className="bt-stat-label">Engagement around {hourLabel(t.hour)}</p>
        </div>
        <div className="bt-stat">
          <p className="bt-stat-value">{rate(t.other_rate)}</p>
          <p className="bt-stat-label">At other times</p>
        </div>
        <div className="bt-stat">
          <p className="bt-stat-value">{t.posts}</p>
          <p className="bt-stat-label">
            Of your own posts, {t.hour_posts} around {hourLabel(t.hour)}
          </p>
        </div>
      </div>
      <div className="bt-foot">
        {demo}
        {t.hour_rate.provisional || t.other_rate.provisional ? (
          <Badge tone="info">
            <Term term={GLOSSARY.provisional.term} explanation={GLOSSARY.provisional.explanation}>
              {GLOSSARY.provisional.plain}
            </Term>
          </Badge>
        ) : null}
        <span>Last 180 days. {t.caveat}</span>
      </div>
    </section>
  );
}

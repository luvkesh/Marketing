"use client";

import { Badge, Button, Term } from "@mos/ui";
import { useEffect, useState } from "react";

import { type BestTime, bestTimeFor, channelOf, evidence, hourLabel } from "@/lib/best-time";
import { channelLabel } from "@/lib/calendar";
import { GLOSSARY } from "@/lib/glossary";
import { formatMetric } from "@/lib/metrics";

/** A median rate in the MetricValue envelope; never a zero for a missing one. */
const rate = (v: BestTime["hour_rate"]) => (v.status === "ok" && v.value !== null ? formatMetric(v.value, v.unit, v.currency ?? null) : "not available");

/**
 * Under the Time field: the time of day this business's own posts on the chosen channel did
 * best at, or why there is no suggestion yet. It follows the channel chosen in the same form
 * and never fills the time in by itself: the button does, when pressed.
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
    select.addEventListener("change", read);
    return () => select.removeEventListener("change", read);
  }, [placementId]);

  const t = bestTimeFor(times, channel);
  if (!t) return null;
  const name = channelLabel(t.channel);
  if (t.status !== "suggested" || t.hour === null || t.time === null) {
    return (
      <p className="text-sm text-fg-muted" data-testid="best-time" data-status="none">
        <span className="font-medium text-fg">No best time for {name} yet.</span> {t.reason}
      </p>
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
    <div className="flex flex-col gap-2 rounded-xl border border-border bg-surface-muted p-3 text-sm" data-testid="best-time" data-status="suggested">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">
          Your {name} posts have done best around {hourLabel(t.hour)}.
        </span>
        {t.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
        {t.hour_rate.provisional || t.other_rate.provisional ? (
          <Badge tone="info">
            <Term term={GLOSSARY.provisional.term} explanation={GLOSSARY.provisional.explanation}>
              {GLOSSARY.provisional.plain}
            </Term>
          </Badge>
        ) : null}
        <Button type="button" variant="secondary" size="sm" onClick={use}>
          Use {hourLabel(t.hour)}
        </Button>
        <span role="status" className="text-fg-muted">
          {used ? "Time set." : ""}
        </span>
      </div>
      <p className="text-fg-muted">
        {evidence(t)} Engagement around {hourLabel(t.hour)}: <span className="font-medium tabular-nums text-fg">{rate(t.hour_rate)}</span>. At other
        times: <span className="font-medium tabular-nums text-fg">{rate(t.other_rate)}</span>. {t.caveat}
      </p>
    </div>
  );
}

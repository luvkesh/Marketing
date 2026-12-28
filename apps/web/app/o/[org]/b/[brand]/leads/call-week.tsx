import type { components } from "@mos/api-client";

import { clockLabel, weekOfCalls } from "@/lib/booking";
import { count } from "@/lib/numbers";

export type BookedCalls = components["schemas"]["BookedCallsOut"];

/** Lead Hunter: the calls leads booked for the next 7 days, as a week calendar. */
export function CallWeek({ calls, now }: { calls: BookedCalls; now: Date }) {
  const zone = calls.time_zone;
  const days = weekOfCalls(calls.calls, zone, now);
  const total = days.reduce((n, d) => n + d.calls.length, 0);
  return (
    <section className="mos-panel mt-6" aria-labelledby="call-week" data-testid="call-week">
      <div className="mos-panel-head">
        <h2 id="call-week" className="mos-panel-title">
          Calls this week
        </h2>
        <span className="mos-panel-count">
          <b>{count(total)}</b> {total === 1 ? "call" : "calls"} booked
        </span>
      </div>
      {total === 0 ? (
        <p className="mos-board-empty">No calls booked for the next 7 days. Booked calls show here by day.</p>
      ) : (
        <ol className="mos-week" aria-label="The next 7 days">
          {days.map((d) => (
            <li key={d.key} className="mos-week-day" data-empty={d.calls.length ? undefined : ""}>
              <span className="mos-week-name">{d.name}</span>
              {d.calls.length ? (
                <ul className="mos-week-calls">
                  {d.calls.map((c) => (
                    <li key={c.id} className="mos-call">
                      <b>{clockLabel(c.starts_at, zone)}</b>
                      <span>{c.lead_name}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <span className="mos-week-slot">No calls</span>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

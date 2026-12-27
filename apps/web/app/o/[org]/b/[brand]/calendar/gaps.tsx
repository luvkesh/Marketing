import { Card } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { addDays, channelLabel } from "@/lib/calendar";
import { contentGaps, GAP_DAYS_AHEAD, GAP_DAYS_BACK, plannedFromCounts } from "@/lib/calendar-gaps";
import { dayLabel } from "@/lib/periods";

/**
 * Where the next two weeks are empty. Reads the calendar's day counts (every entry, counted
 * by the API with no cap), so it shows what is (not) planned and makes no claim about results.
 */
export async function ContentGaps({
  org,
  brand,
  today,
  returnTo,
}: {
  org: string;
  brand: string;
  today: string;
  returnTo: string;
}) {
  const client = await api(returnTo);
  const days = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-days", {
      params: {
        path: { org_id: org, brand_id: brand },
        query: { from: addDays(today, -GAP_DAYS_BACK), to: addDays(today, GAP_DAYS_AHEAD - 1) },
      },
    }),
    returnTo,
  );
  const gaps = contentGaps(plannedFromCounts(days), today);
  if (gaps.runs.length === 0 && gaps.channels.length === 0) return null;
  const week = (day: string) => `/o/${org}/b/${brand}/calendar?view=week&date=${day}`;
  return (
    <Card role="region" aria-labelledby="content-gaps" data-testid="content-gaps">
      <h2 id="content-gaps" className="mb-2 font-medium">
        Gaps in the next two weeks
      </h2>
      <p className="mb-3 text-[0.8125rem] text-fg-muted">Days and channels with nothing planned. Cancelled entries do not count.</p>
      <ul className="flex flex-col gap-1.5 text-sm">
        {gaps.runs.map((r) => (
          <li key={r.from}>
            <Link href={week(r.from)} className="text-accent hover:underline">
              {dayLabel(r.from)} to {dayLabel(r.to)}
            </Link>
            <span className="text-fg-muted"> · {r.days} days with nothing planned</span>
          </li>
        ))}
        {gaps.channels.map((c) => (
          <li key={c.channel}>
            {channelLabel(c.channel)}
            <span className="text-fg-muted"> · nothing planned, last entry {dayLabel(c.last)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

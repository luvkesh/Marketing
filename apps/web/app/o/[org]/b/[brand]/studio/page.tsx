import { Badge, Button, Card, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import { PenLine } from "lucide-react";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { GlossaryTerm } from "@/components/glossary-term";
import { api, data } from "@/lib/api";
import { placement } from "@/lib/calendar";
import { dayLabel } from "@/lib/periods";
import { BRIEF_TONE, STATUS_LABEL, byAttention, entryWindow, wallClock } from "@/lib/studio";

import { startBrief } from "./actions";

export default async function Studio({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/studio`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const window = entryWindow(new Date());
  const [allBriefs, entries] = await Promise.all([
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", { params: { path, query: { limit: 200 } } })
      .then((r) => data(r)),
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
        params: {
          path,
          query: {
            from: window.from,
            to: window.to,
            status: ["idea", "planned", "in_production"],
          },
        },
      })
      .then((r) => data(r)),
  ]);
  const briefs = byAttention(allBriefs);
  const briefed = new Set(briefs.filter((b) => b.status !== "superseded").map((b) => b.calendar_entry_id));
  const open = entries.filter((e) => !briefed.has(e.id));
  return (
    <>
      <PageHeader
        title="Studio"
        description="From brief, to main version, to a version for each channel. Every version is checked, and nobody approves their own work."
        actions={
          <div className="flex flex-wrap gap-2">
            <Button asChild>
              <Link href={`${base}/photo`}>Snap a photo</Link>
            </Button>
            <Button asChild variant="secondary">
              <Link href={`/o/${org}/b/${brand}/trends`}>Trends</Link>
            </Button>
            <Button asChild variant="secondary">
              <Link href={`${base}/publishing`}>Publishing</Link>
            </Button>
          </div>
        }
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <Card className="overflow-x-auto p-0">
          {briefs.length === 0 ? (
            <div className="p-5">
              <EmptyState title="No briefs yet" icon={PenLine}>
                Start one with the form from an entry on the calendar.
              </EmptyState>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="px-4 py-2 font-medium">
                    <GlossaryTerm id="brief" />
                  </th>
                  <th className="px-4 py-2 font-medium">Channel</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Due</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {briefs.map((b) => (
                  <tr key={b.id} data-testid="brief">
                    <td className="px-4 py-2">
                      <Link className="font-medium hover:underline" href={`${base}/briefs/${b.id}`}>
                        {b.topic}
                      </Link>
                      <p className="flex items-center gap-1.5 text-[12px] text-fg-muted">
                        Version {b.version}
                        {b.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                      </p>
                    </td>
                    <td className="px-4 py-2 text-fg-muted">{placement(b)}</td>
                    <td className="px-4 py-2">
                      <Badge tone={BRIEF_TONE[b.status] ?? "neutral"}>{STATUS_LABEL[b.status] ?? b.status}</Badge>
                    </td>
                    <td className="px-4 py-2 tabular-nums text-fg-muted">{b.due_on ? dayLabel(b.due_on) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card>
          <h2 className="mb-1 font-medium">Start a brief</h2>
          <p className="mb-4 text-[13px] text-fg-muted">
            The brief takes its topic, goal, number to track, channel and format from the calendar entry.
          </p>
          {open.length === 0 ? (
            <p className="text-[13px] text-fg-muted">
              Every calendar entry in the next six months has a brief.{" "}
              <Link className="text-accent hover:underline" href={`/o/${org}/b/${brand}/calendar`}>
                Plan an entry
              </Link>
              .
            </p>
          ) : (
            <ActionForm action={startBrief.bind(null, org, brand)} submitLabel="Start brief">
              <Field id="entry" label="Calendar entry">
                <Select id="entry" name="calendar_entry_id" required defaultValue="">
                  <option value="" disabled>
                    Choose…
                  </option>
                  {open.map((e) => (
                    <option key={e.id} value={e.id}>
                      {wallClock(e.planned_local)} · {placement(e)} · {e.topic}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field
                id="key-messages"
                label="Key messages (optional)"
                hint="One per line. You can add them later, but a brief needs at least one before it goes for review."
              >
                <Textarea id="key-messages" name="key_messages" rows={3} maxLength={5000} />
              </Field>
              <Field id="cta" label="What readers should do (optional)" hint="A call to action, such as Book now.">
                <Input id="cta" name="cta" maxLength={200} />
              </Field>
            </ActionForm>
          )}
        </Card>
      </div>
    </>
  );
}

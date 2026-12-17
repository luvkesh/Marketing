import { Badge, Button, Card, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { api, data } from "@/lib/api";
import { BRIEF_TONE, STATUS_LABEL, byAttention, entryWindow, wallClock } from "@/lib/studio";

import { startBrief } from "./actions";

export default async function Studio({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/studio`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const briefs = byAttention(
    data(await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/briefs", { params: { path, query: { limit: 200 } } })),
  );
  const window = entryWindow(new Date());
  const entries = data(
    await client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/calendar-entries", {
      params: {
        path,
        query: {
          from: window.from,
          to: window.to,
          status: ["idea", "planned", "in_production"],
        },
      },
    }),
  );
  const briefed = new Set(briefs.filter((b) => b.status !== "superseded").map((b) => b.calendar_entry_id));
  const open = entries.filter((e) => !briefed.has(e.id));
  return (
    <>
      <PageHeader
        title="Studio"
        description="Briefs, master content and channel adaptations. Everything passes the QA checks, and the person who wrote a version never approves it."
        actions={
          <div className="flex gap-2">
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
              <EmptyState title="No briefs yet">Start one from a planned calendar entry.</EmptyState>
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b border-border text-left text-[13px] text-fg-muted">
                <tr>
                  <th className="px-4 py-2 font-medium">Brief</th>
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
                      <p className="text-[12px] text-fg-muted">
                        v{b.version}
                        {b.data_realm === "demo" ? " · demo" : ""}
                      </p>
                    </td>
                    <td className="px-4 py-2 text-fg-muted">
                      {b.channel} {b.format}
                    </td>
                    <td className="px-4 py-2">
                      <Badge tone={BRIEF_TONE[b.status] ?? "neutral"}>{STATUS_LABEL[b.status] ?? b.status}</Badge>
                    </td>
                    <td className="px-4 py-2 tabular-nums text-fg-muted">{b.due_on ?? "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <Card>
          <h2 className="mb-1 font-medium">Start a brief</h2>
          <p className="mb-4 text-[13px] text-fg-muted">
            The brief takes its topic, objective, KPI, channel and format from the calendar entry.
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
                      {wallClock(e.planned_local)} · {e.channel} {e.format} · {e.topic}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field id="key-messages" label="Key messages (optional)" hint="One per line.">
                <Textarea id="key-messages" name="key_messages" rows={3} maxLength={5000} />
              </Field>
              <Field id="cta" label="Call to action (optional)">
                <Input id="cta" name="cta" maxLength={200} />
              </Field>
            </ActionForm>
          )}
        </Card>
      </div>
    </>
  );
}

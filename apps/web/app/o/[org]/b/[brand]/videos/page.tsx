import { Badge, Card, EmptyState, PageHeader, buttonVariants } from "@mos/ui";
import Link from "next/link";

import { api, data } from "@/lib/api";
import { FORMAT_LABEL, STATUS_LABEL, STATUS_TONE, plannedDay } from "@/lib/video-maker";

export default async function VideoMaker({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/videos`;
  const client = await api(base);
  const path = { org_id: org, brand_id: brand };
  const projects = await client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects", { params: { path } })
    .then((r) => data(r));
  return (
    <>
      <PageHeader
        title="Video maker"
        description="Short videos with a hook in the first seconds, a steady pace and one idea, made once and cut for Shorts, Reels and posts."
        actions={
          <span className="flex flex-wrap items-center gap-3">
            <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/starring-you`}>
              Starring You
            </Link>
            <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/week`}>
              A week of videos
            </Link>
            <Link className="text-[0.8125rem] text-accent hover:underline" href={`${base}/people`}>
              People in your videos
            </Link>
            <Link className={buttonVariants({ variant: "primary" })} href={`${base}/new`}>
              Plan a video
            </Link>
          </span>
        }
      />
      {projects.length === 0 ? (
        <Card>
          <EmptyState title="No videos yet">
            Plan one: start with the hook, add a few scenes and an ending. The checks tell you what to fix before it is made.
          </EmptyState>
        </Card>
      ) : (
        <ul className="grid gap-3" data-testid="video-projects">
          {projects.map((p) => (
            <li key={p.id}>
              <Card className="flex flex-wrap items-center justify-between gap-3">
                <span className="flex flex-col gap-1">
                  <Link className="font-medium text-fg hover:underline" href={`${base}/${p.id}`}>
                    {p.title}
                  </Link>
                  <span className="text-[0.8125rem] text-fg-muted">
                    {p.seconds} s · {p.formats.map((f) => FORMAT_LABEL[f]).join(", ")}
                    {p.planned_for ? ` · for ${plannedDay(p.planned_for)}` : ""}
                  </span>
                </span>
                <Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

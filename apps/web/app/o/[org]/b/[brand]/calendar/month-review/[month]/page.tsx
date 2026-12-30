import { Badge, buttonVariants, Card, EmptyState, InlineAlert, PageHeader } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { PostPreview } from "@/components/post-preview";
import { api, data } from "@/lib/api";
import { autoStage } from "@/lib/inspirations";
import { approveMonthLabel, postKind, postWhen, reviewMonth, splitMonth } from "@/lib/month-review";
import { monthLabel } from "@/lib/monthly-plans";
import { can, rightsIn } from "@/lib/roles";

import { approvePosts } from "../actions";

/**
 * The month review (one-click month approval, owner 2026-12-30: "The user can approve
 * individual posts, multiple together, or even an entire month in one click"). Every post the
 * AI team finished for the month, as it will look, with its pictures and day; approve one, the
 * ones ticked, or all of them. The API approves each post's brief, main version and post with
 * the same rules as one at a time, and says which it left out and why. Nothing is published.
 */
export default async function MonthReview({ params }: { params: Promise<{ org: string; brand: string; month: string }> }) {
  const { org, brand, month: raw } = await params;
  const month = reviewMonth(raw);
  if (!month) notFound();
  const base = `/o/${org}/b/${brand}`;
  const returnTo = `${base}/calendar/month-review/${month}`;
  const client = await api(returnTo);
  const path = { org_id: org, brand_id: brand };
  const [me, brandRow, posts] = await Promise.all([
    client.GET("/api/v1/me").then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}", { params: { path } }).then((r) => data(r, returnTo)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/auto-posts", { params: { path } }).then((r) => data(r, returnTo)),
  ]);
  const { ready, approved, waiting } = splitMonth(posts, month);
  const versions = await Promise.all(
    ready.map((p) =>
      client
        .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/adaptations/{adaptation_id}", {
          params: { path: { ...path, adaptation_id: p.adaptation_id ?? "" } },
        })
        .then((r) => data(r, returnTo)),
    ),
  );
  const canApprove = can(rightsIn(me, org), "content.approve");
  const mine = ready.some((p) => p.started_by === me.id);
  const action = approvePosts.bind(null, org, brand, month);
  const ownTick = mine ? (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" name="self_approve" value="yes" className="size-4" />
      Some of these are posts I asked for: I approve those myself (my role allows it)
    </label>
  ) : null;

  return (
    <>
      <PageHeader
        title={`Review ${monthLabel(month)}`}
        description="Every post your AI team finished for the month, as it will look. Approving a post approves its brief, its main version and the post, in that order. Nothing goes out at the click: publishing follows your AI permission level."
        actions={
          <Link href={`${base}/calendar`} className={buttonVariants({ variant: "secondary" })}>
            Back to Calendar
          </Link>
        }
      />
      <div className="flex max-w-5xl flex-col gap-4">
        {ready.length === 0 && approved.length === 0 && waiting.length === 0 ? (
          <EmptyState title="No posts from your AI team this month">
            Plan the month, then ask your AI team to make its posts. They show here once written.
          </EmptyState>
        ) : null}

        {ready.length > 0 && canApprove ? (
          <Card role="region" aria-label="Approve" className="flex flex-col gap-3">
            <p className="text-sm">
              {ready.length} {ready.length === 1 ? "post is" : "posts are"} ready. Untick a post to leave it out of
              &quot;Approve selected&quot;.
            </p>
            <ActionForm
              id="approve-selected"
              action={action}
              submitLabel="Approve selected"
              variant="secondary"
              confirmOnSave={false}
              also={[{ label: approveMonthLabel(ready.length), name: "whole", value: "month", variant: "primary" }]}
              className="flex flex-col gap-3"
            >
              {ownTick}
            </ActionForm>
          </Card>
        ) : null}
        {ready.length > 0 && !canApprove ? (
          <InlineAlert tone="info" title="Someone whose role can approve content decides these posts." />
        ) : null}

        {approved.length > 0 ? (
          <Card role="region" aria-label="Approved" className="flex flex-col gap-3">
            <h2 className="font-medium">
              Approved: {approved.length} {approved.length === 1 ? "post" : "posts"}
            </h2>
            <p className="text-[0.8125rem] text-fg-muted">
              These wait to be scheduled. Publishing follows your AI permission level.
            </p>
            <ul className="flex flex-col gap-2">
              {approved.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-2 border-b border-border pb-2 last:border-0">
                  <span className="font-medium">{p.topic ?? "A post"}</span>
                  <Badge tone={autoStage(p.stage).tone}>{autoStage(p.stage).label}</Badge>
                  {p.planned_local ? <span className="text-[0.8125rem] text-fg-muted">{postWhen(p.planned_local)}</span> : null}
                  {p.adaptation_id ? (
                    <Link href={`${base}/studio/adaptations/${p.adaptation_id}`} className="text-[0.8125rem] underline">
                      Open it
                    </Link>
                  ) : null}
                </li>
              ))}
            </ul>
          </Card>
        ) : null}

        {waiting.length > 0 ? (
          <Card role="region" aria-label="Needs something first" className="flex flex-col gap-3">
            <h2 className="font-medium">Needs something first</h2>
            <ul className="flex flex-col gap-2">
              {waiting.map((p) => (
                <li key={p.id} className="flex flex-col gap-1 border-b border-border pb-2 last:border-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{p.topic ?? "A post"}</span>
                    <Badge tone={autoStage(p.stage).tone}>{autoStage(p.stage).label}</Badge>
                    {p.planned_local ? <span className="text-[0.8125rem] text-fg-muted">{postWhen(p.planned_local)}</span> : null}
                  </div>
                  {p.waiting ? <p className="text-[0.8125rem] text-fg-muted">{p.waiting}</p> : null}
                  {p.brief_id ? (
                    <Link href={`${base}/studio/briefs/${p.brief_id}`} className="text-[0.8125rem] underline">
                      Open it
                    </Link>
                  ) : null}
                </li>
              ))}
            </ul>
          </Card>
        ) : null}

        {ready.length > 0 ? (
          <ol className="flex flex-col gap-4" aria-label="Ready posts">
            {ready.map((p, i) => {
              const version = versions[i];
              if (!version) return null;
              const media = version.asset_version_ids.map((id) => `${base}/assets/versions/${id}/file`);
              return (
                <li key={p.id}>
                  <Card className="flex flex-col gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      {canApprove ? (
                        <input
                          type="checkbox"
                          form="approve-selected"
                          name="post"
                          value={p.id}
                          defaultChecked
                          aria-label={`Include ${p.topic ?? "this post"} in Approve selected`}
                          className="size-4"
                        />
                      ) : null}
                      <h2 className="font-medium">{p.topic ?? "A post"}</h2>
                      {p.planned_local ? <Badge tone="neutral">{postWhen(p.planned_local)}</Badge> : null}
                      <Badge tone="neutral">{postKind(p.channel, p.format)}</Badge>
                      <Badge tone="success">Every check passed</Badge>
                      {p.ahead ? <Badge tone="info">Pictures picked by your AI team</Badge> : null}
                    </div>
                    <PostPreview
                      brandName={brandRow.name}
                      channel={version.channel}
                      format={version.format}
                      copy={version.copy as Record<string, string | string[]>}
                      media={media}
                    />
                    <div className="flex flex-wrap items-center gap-2">
                      <Link
                        href={`${base}/studio/adaptations/${version.id}`}
                        className={buttonVariants({ variant: "secondary", size: "sm" })}
                      >
                        Change words or pictures
                      </Link>
                      {canApprove ? (
                        <ActionForm
                          action={action}
                          submitLabel="Approve this post"
                          variant="secondary"
                          confirmOnSave={false}
                          className="flex items-center gap-2"
                        >
                          <input type="hidden" name="only" value={p.id} />
                          {p.started_by === me.id ? (
                            <label className="flex items-center gap-2 text-sm">
                              <input type="checkbox" name="self_approve" value="yes" className="size-4" />I asked for
                              this post: I approve it myself
                            </label>
                          ) : null}
                        </ActionForm>
                      ) : null}
                    </div>
                  </Card>
                </li>
              );
            })}
          </ol>
        ) : null}
      </div>
    </>
  );
}

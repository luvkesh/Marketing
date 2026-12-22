import { Badge, Card, EmptyState, PageHeader } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { MetricValue } from "@/components/metric-value";
import { MANAGER_ROLES } from "@/lib/ads";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { channelLabel, placement } from "@/lib/calendar";
import { contentTitle } from "@/lib/results";
import { dateOnly } from "@/lib/when";

import { makePostAgain, refreshHeroPosts } from "./actions";

const PLANNER_ROLES: readonly string[] = ["owner", "admin", "marketer"];

async function heroPosts(org: string, brand: string) {
  const client = await api(`/o/${org}/b/${brand}/analytics/hero-posts`);
  return client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/hero-posts", { params: { path: { org_id: org, brand_id: brand } } })
    .then(data);
}

/**
 * Hero posts (backlog 7.3.2): the brand's verified posts scored by hero_score@1 against
 * its usual posts, the candidates first, each with why in plain words and the statistics
 * term on hover.
 */
export default async function HeroPosts({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const zone = await brandTimeZone(org, brand);
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/analytics/hero-posts`);
  const [me, posts, published] = await Promise.all([
    client.GET("/api/v1/me").then(data),
    heroPosts(org, brand),
    // Only for each card's first words; a card without them still shows.
    client
      .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/publications", {
        params: { path: { org_id: org, brand_id: brand }, query: { status: "published" } },
      })
      .then((r) => r.data ?? []),
  ]);
  const titles = new Map(published.map((p) => [p.id, contentTitle(p.content)]));
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  const adsManager = MANAGER_ROLES.includes(role);
  // Planning an entry and drafting its brief (planning.write and creative.write).
  const planner = PLANNER_ROLES.includes(role);
  const candidates = posts.filter((p) => p.candidate);
  const others = posts.filter((p) => !p.candidate);
  return (
    <>
      <PageHeader
        title="Posts doing better than usual"
        description="Your standout posts, measured against your usual ones over 90 days. Boost a winner, or make a new post like it in one step."
      />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <Link className="text-sm text-accent hover:underline" href={`${base}/analytics`}>
          Back to Results
        </Link>
        <ActionForm action={refreshHeroPosts.bind(null, org, brand)} submitLabel="Check posts now" pendingLabel="Checking…" variant="secondary" />
      </div>
      {posts.length === 0 ? (
        <Card>
          <EmptyState title="No posts to compare yet">
            Posts published from here are compared once their numbers are read, and only when there are at least 20 posts on a channel and
            format. Choose &quot;Check posts now&quot; to look again.
          </EmptyState>
        </Card>
      ) : (
        <>
          <h2 className="mb-2 font-medium">Doing much better than usual</h2>
          {candidates.length === 0 ? (
            <p className="mb-4 text-sm text-fg-muted" data-testid="no-hero-posts">
              No post is doing much better than the usual ones yet.
            </p>
          ) : (
            <ul className="mb-6 flex flex-col gap-3" data-testid="hero-candidates">
              {candidates.map((p) => (
                <HeroPost key={p.publication_id} post={p} title={titles.get(p.publication_id) ?? null} org={org} brand={brand} adsManager={adsManager} planner={planner} zone={zone} />
              ))}
            </ul>
          )}
          <details className="mb-4">
            <summary className="cursor-pointer text-sm font-medium">Other posts ({others.length})</summary>
            <ul className="mt-3 flex flex-col gap-3" data-testid="other-posts">
              {others.map((p) => (
                <HeroPost key={p.publication_id} post={p} title={titles.get(p.publication_id) ?? null} org={org} brand={brand} adsManager={false} planner={planner} zone={zone} />
              ))}
            </ul>
          </details>
        </>
      )}
    </>
  );
}

type HeroPostOut = Awaited<ReturnType<typeof heroPosts>>[number];

function HeroPost({
  post,
  title,
  org,
  brand,
  adsManager,
  planner,
  zone,
}: {
  post: HeroPostOut;
  /** The post's first words, when its publication was found. */
  title: string | null;
  org: string;
  brand: string;
  adsManager: boolean;
  planner: boolean;
  zone: string;
}) {
  const base = `/o/${org}/b/${brand}`;
  return (
    <li>
      <Card className="flex flex-col gap-3" data-testid="hero-post">
        <h3 className="font-medium" data-testid="hero-title">
          {title ?? placement(post)}
        </h3>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-fg-muted">{placement(post)}</span>
          {post.published_at ? <span className="text-[13px] text-fg-muted">published {dateOnly(post.published_at, zone)}</span> : null}
          {post.candidate ? <Badge tone="success">Hero candidate</Badge> : null}
          {post.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
          <Link className="text-[13px] text-accent hover:underline" href={`${base}/studio/adaptations/${post.adaptation_id}`}>
            Open in the Studio
          </Link>
          {post.url ? (
            <a className="text-[13px] text-accent hover:underline" href={post.url} rel="noreferrer" target="_blank">
              Open on {channelLabel(post.channel)}
            </a>
          ) : null}
        </div>
        <div className="flex flex-wrap items-baseline gap-2 text-sm">
          <span title="hero_score@1: the weighted mean of the components that have a value, 0 to 100">Hero score</span>
          <MetricValue
            value={post.score.value}
            status={post.score.status}
            unit={post.score.unit}
            currency={post.score.currency ?? null}
            classification={post.score.classification}
            reason={post.score.reason}
            realm={post.data_realm}
          />
          <span className="text-[13px] text-fg-muted" title="Share of the weights whose component had a value; missing parts are left out, never counted as zero">
            from {post.coverage}% of what it weighs
          </span>
        </div>
        <ul className="flex flex-col gap-1 text-sm" aria-label="Why">
          {post.why.map((w) => (
            <li key={w.text} title={w.term} data-testid="hero-why">
              {w.text}
            </li>
          ))}
        </ul>
        <details>
          <summary className="cursor-pointer text-[13px] text-fg-muted">How it was scored</summary>
          <table className="mt-2 w-full text-[13px]">
            <thead>
              <tr className="text-left text-fg-muted">
                <th className="font-normal">Part</th>
                <th className="font-normal">Weight</th>
                <th className="font-normal">Value</th>
              </tr>
            </thead>
            <tbody>
              {post.components.map((c) => (
                <tr key={c.key} data-testid="hero-component">
                  <td title={c.term}>{c.label}</td>
                  <td>{c.weight}</td>
                  <td title={c.reason ?? undefined}>{c.value ?? <span className="text-fg-muted">not counted: {c.reason}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
        {post.reuse ? (
          <p className="text-sm" data-testid="post-reuse">
            A new post like this is planned for {dateOnly(post.reuse.planned_at, zone)}.{" "}
            <Link className="text-accent hover:underline" href={`${base}/studio/briefs/${post.reuse.brief_id}`}>
              Open its brief
            </Link>
            {post.reuse.left_out.length ? <span className="block text-[13px] text-fg-muted">Left out: {post.reuse.left_out.join(" ")}</span> : null}
          </p>
        ) : planner ? (
          <ActionForm
            action={makePostAgain.bind(null, org, brand, post.publication_id)}
            submitLabel="Make a new post like this"
            pendingLabel="Planning…"
            variant="secondary"
            className="flex flex-col gap-2"
          />
        ) : null}
        {adsManager ? (
          <Link className="text-sm text-accent hover:underline" href={`${base}/ads?from_post=${post.publication_id}`}>
            Start an ad from this post
          </Link>
        ) : null}
      </Card>
    </li>
  );
}

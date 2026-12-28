import type { components } from "@mos/api-client";

import { ChannelLogo } from "@/components/channel-logo";
import { MetricValue } from "@/components/metric-value";
import { platformLabel } from "@/lib/integrations";
import { count } from "@/lib/numbers";
import { dateOnly } from "@/lib/when";

// Only the parts of each MetricValue the page shows (the period tuple is left out).
type Count = Pick<
  components["schemas"]["MetricValue"],
  "value" | "status" | "unit" | "currency" | "classification" | "reason" | "data_realm"
>;
type Post = Omit<components["schemas"]["PostLeadsOut"], "leads_found" | "calls_booked" | "leads_won"> & {
  leads_found: Count;
  calls_booked: Count;
  leads_won: Count;
};
export type PostsLeads = { posts: Post[] };

function Figure({ label, value }: { label: string; value: Count }) {
  return (
    <span className="flex flex-col items-end">
      <span className="text-[0.75rem] text-fg-muted">{label}</span>
      <MetricValue
        value={value.value}
        status={value.status}
        unit={value.unit}
        currency={value.currency ?? null}
        classification={value.classification}
        reason={value.reason}
        realm={value.data_realm}
      />
    </span>
  );
}

/** Lead Hunter: the posts that first brought leads in the last 30 days, most leads first. */
export function PostLeads({ posts, zone }: { posts: PostsLeads; zone: string }) {
  const total = posts.posts.length;
  return (
    <section className="mos-panel mt-6" aria-labelledby="post-leads" data-testid="post-leads">
      <div className="mos-panel-head">
        <h2 id="post-leads" className="mos-panel-title">
          Posts that bring leads
        </h2>
        <span className="mos-panel-count">
          <b>{count(total)}</b> {total === 1 ? "post" : "posts"}, last 30 days
        </span>
      </div>
      {total === 0 ? (
        <p className="mos-board-empty">
          No lead came from a post in the last 30 days yet. When someone who comments on a post becomes a lead, the post shows here.
        </p>
      ) : (
        <ul>
          {posts.posts.map((p) => (
            <li key={p.publication_id} className="mos-list-row" data-testid="post-lead">
              <div className="mos-list-row-main flex items-center gap-2">
                {p.channel ? <ChannelLogo channel={p.channel} tile size={22} /> : null}
                <span className="flex flex-col">
                  {p.url ? (
                    <a className="font-medium text-accent hover:underline" href={p.url} target="_blank" rel="noreferrer">
                      {p.channel ? `${platformLabel(p.channel)} post` : "A post"}
                    </a>
                  ) : (
                    <span className="font-medium">{p.channel ? `${platformLabel(p.channel)} post` : "A post no longer here"}</span>
                  )}
                  {p.published_at ? (
                    <span className="text-[0.75rem] text-fg-muted">Posted {dateOnly(p.published_at, zone)}</span>
                  ) : null}
                </span>
              </div>
              <div className="mos-list-row-actions">
                <Figure label="Leads" value={p.leads_found} />
                <Figure label="Calls" value={p.calls_booked} />
                <Figure label="Won" value={p.leads_won} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

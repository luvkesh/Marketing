import { Badge, Card, Disclosure, EmptyState, PageHeader } from "@mos/ui";
import Link from "next/link";
import { notFound } from "next/navigation";

import type { components } from "@mos/api-client";

import { MetricValue } from "@/components/metric-value";
import { api, data } from "@/lib/api";
import { CONTACT_ROLES } from "@/lib/contacts";
import { leadBand, pointsText } from "@/lib/leads";

type LeadOut = components["schemas"]["LeadOut"];
type MetricLike = Pick<
  LeadOut["score"],
  "value" | "status" | "unit" | "currency" | "classification" | "reason" | "data_realm"
>;
type Lead = Omit<LeadOut, "score"> & { score: MetricLike };

const when = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium" });

/** Lead scoring (growth backlog EG.5): the brand's contacts ranked by what they did, each
 * score with the facts behind it, worked out in code by rule lead-score@1. */
export default async function Leads({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}`;
  const client = await api(`${base}/leads`);
  const me = await client.GET("/api/v1/me").then(data);
  const role = me.memberships.find((m) => m.organization_id === org)?.role ?? "viewer";
  // People's details: the page is not listed for other roles, and the API refuses them.
  if (!CONTACT_ROLES.includes(role)) notFound();
  const leads: Lead[] = await client
    .GET("/api/v1/orgs/{org_id}/brands/{brand_id}/leads", { params: { path: { org_id: org, brand_id: brand }, query: { limit: 100 } } })
    .then(data);
  return (
    <>
      <PageHeader
        title="Leads"
        description="The contacts most likely to buy, from what they did recently: signing up, messaging you on WhatsApp and reading your broadcasts."
      />
      <Disclosure label="How the score works" openLabel="Hide how the score works" className="mb-4">
        <p className="max-w-2xl text-[13px] text-fg-muted">
          A sign-up through a form is worth 20 points, a sign-up confirmed by a link 30, each WhatsApp message they send 15
          (the newest three count) and each broadcast they read 5 (the newest four count). Points halve every 30 days, and
          only the last 180 days count, up to 100. 60 or more is hot and 30 or more is warm. Someone who did none of these
          has no score, not a score of zero. Email opens and clicks are not tracked, and orders are not linked to contacts
          yet, so neither counts.
        </p>
      </Disclosure>
      {leads.length === 0 ? (
        <Card>
          <EmptyState title="No leads yet">
            Leads appear when contacts sign up, message you on WhatsApp or read a broadcast.{" "}
            <Link className="text-accent hover:underline" href={`${base}/contacts`}>
              Go to contacts
            </Link>
          </EmptyState>
        </Card>
      ) : (
        <ul className="flex flex-col gap-3" data-testid="leads">
          {leads.map((lead) => {
            const band = leadBand(lead.band);
            return (
              <li key={lead.contact_id}>
                <Card className="flex flex-col gap-2">
                  <div className="flex flex-wrap items-center gap-3">
                    <Link className="font-medium text-accent hover:underline" href={`${base}/contacts/${lead.contact_id}`}>
                      {lead.name || "Contact without a name"}
                    </Link>
                    <Badge tone={band.tone}>{band.label}</Badge>
                    {lead.data_realm === "demo" ? <Badge tone="warning">Demo data</Badge> : null}
                    <span className="ml-auto">
                      <MetricValue
                        value={lead.score.value}
                        status={lead.score.status}
                        unit={lead.score.unit}
                        currency={lead.score.currency ?? null}
                        classification={lead.score.classification}
                        reason={lead.score.reason}
                        realm={lead.score.data_realm}
                      />
                    </span>
                  </div>
                  {lead.last_activity ? (
                    <p className="text-[13px] text-fg-muted">Last activity {when(lead.last_activity)}</p>
                  ) : null}
                  <Disclosure label="Why this score" openLabel="Hide the reasons">
                    <ul className="flex flex-col gap-1 pt-2 text-[13px]">
                      {lead.facts.map((f, i) => (
                        <li key={`${f.kind}-${i}`}>
                          {f.label}, {when(f.at)}: {pointsText(f.points)}
                        </li>
                      ))}
                    </ul>
                  </Disclosure>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

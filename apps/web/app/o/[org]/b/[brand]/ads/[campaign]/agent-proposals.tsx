import { Badge, Card, Field, Input } from "@mos/ui";

import { ActionForm } from "@/components/action-form";
import { CONFIDENCE_LABEL, notesOf, outdated, waitingProposals, warningLine } from "@/lib/ad-proposals";
import { type AdCampaign, type AdDecision, DECISION_KIND, expectedLine, refsLine } from "@/lib/ads";
import { formatMinor } from "@/lib/money";

import { approveProposal, rejectProposal } from "./proposal-actions";

function change(d: AdDecision, currency: string): string | null {
  const ch = d.change as { previous_minor?: number; budget_minor?: number; budget_kind?: string };
  if (d.kind !== "budget_change" || typeof ch.budget_minor !== "number") return null;
  const unit = ch.budget_kind === "daily" ? " a day" : " in total";
  const from = typeof ch.previous_minor === "number" ? `from ${formatMinor(ch.previous_minor, currency)} ` : "";
  return `${from}to ${formatMinor(ch.budget_minor, currency)}${unit}`;
}

/**
 * The paid media agent's suggestions for this campaign, each waiting for a person
 * (backlog 7.4.5). Approving asks the Action Gateway as you, like your own decision;
 * rejecting changes nothing. Shown only while there are suggestions.
 */
export function AgentProposals({
  org,
  brand,
  c,
  decisions,
  manager,
}: {
  org: string;
  brand: string;
  c: AdCampaign;
  decisions: AdDecision[];
  manager: boolean;
}) {
  const waiting = waitingProposals(decisions);
  if (waiting.length === 0) return null;
  return (
    <Card role="region" aria-labelledby="ad-proposals" className="mb-4 flex flex-col gap-3" data-testid="ad-proposals">
      <h2 id="ad-proposals" className="font-medium">
        Suggested by your AI media buyer
      </h2>
      <p className="text-[0.8125rem] text-fg-muted">
        The agent read this campaign&apos;s spend and numbers and suggests a change. Nothing happens until a person approves it;
        then it is checked like your own decision.
      </p>
      <ul className="flex flex-col gap-3">
        {waiting.map((d) => {
          const notes = notesOf(d);
          const stale = outdated(d, c.version);
          const amount = change(d, c.currency);
          return (
            <li key={d.id} className="flex flex-col gap-2 border-b border-border pb-3 last:border-0 last:pb-0" data-testid="ad-proposal">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{DECISION_KIND[d.kind] ?? d.kind}</span>
                {amount ? <span className="text-sm">{amount}</span> : null}
                {notes.confidence ? (
                  <Badge tone={notes.confidence === "high" ? "success" : "neutral"}>{CONFIDENCE_LABEL[notes.confidence]}</Badge>
                ) : null}
              </div>
              <p className="text-sm">{d.rationale}</p>
              <p className="text-[0.8125rem] text-fg-muted">Based on {refsLine(d.data_refs, d.ad_campaign_id)}</p>
              <p className="text-[0.8125rem]">Expected: {expectedLine(d.expected_outcome, c.currency)}</p>
              {notes.warnings.map((w) => (
                <p key={w} className="text-[0.8125rem]">
                  <Badge tone="warning">Look closely</Badge> {warningLine(w)}
                </p>
              ))}
              {stale ? (
                <p className="text-[0.8125rem] text-fg-muted">The campaign changed since this was suggested, so it can no longer be approved.</p>
              ) : null}
              {manager ? (
                <div className="flex flex-wrap items-end gap-3">
                  {stale ? null : (
                    <ActionForm
                      action={approveProposal.bind(null, org, brand, c.id, d.id)}
                      submitLabel="Approve"
                      pendingLabel="Asking…"
                    >
                      <input type="hidden" name="version" value={c.version} />
                    </ActionForm>
                  )}
                  <ActionForm
                    action={rejectProposal.bind(null, org, brand, c.id, d.id)}
                    submitLabel="Reject"
                    variant="secondary"
                    pendingLabel="Rejecting…"
                  >
                    <Field id={`note-${d.id}`} label="Why not (optional)">
                      <Input id={`note-${d.id}`} name="note" maxLength={500} />
                    </Field>
                  </ActionForm>
                </div>
              ) : null}
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

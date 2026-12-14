import { Badge, Card, Field, Input, Select } from "@mos/ui";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import {
  CANCELLABLE,
  RESCHEDULABLE,
  destinations,
  inZone,
  localInput,
  publicationStatus,
} from "@/lib/publishing";

import { cancelPublication, markPosted, reschedulePublication, schedulePublication } from "./actions";

type Publication = components["schemas"]["PublicationOut"];
type AccountPublishing = components["schemas"]["AccountPublishingOut"];

/** Where an approved adaptation goes out, when, and what became of it (backlog 5.4.7). */
export function PublishingPanel({
  org,
  brand,
  adaptation,
  publications,
  accounts,
  timeZone,
  canPublish,
}: {
  org: string;
  brand: string;
  adaptation: { id: string; channel: string; format: string; status: string };
  publications: Publication[];
  accounts: AccountPublishing[];
  timeZone: string;
  canPublish: boolean;
}) {
  const choices = destinations(accounts, adaptation.channel, adaptation.format);
  const accountName = new Map(accounts.map((a) => [a.account_id, a.display_name]));
  return (
    <Card className="flex flex-col gap-3" data-testid="publishing">
      <h2 className="font-medium">Publishing</h2>
      {publications.length === 0 ? <p className="text-[13px] text-fg-muted">Not scheduled anywhere yet.</p> : null}
      <ul className="flex flex-col gap-3">
        {publications.map((p) => {
          const status = publicationStatus(p.status);
          const where = p.integration_account_id
            ? (accountName.get(p.integration_account_id) ?? "A connected account")
            : "By hand";
          return (
            <li key={p.id} className="flex flex-col gap-2 border-t border-border pt-3 text-[13px]" data-testid="publication">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{where}</span>
                <span className="flex items-center gap-1">
                  {p.data_realm === "demo" ? <Badge tone="warning">demo</Badge> : null}
                  <Badge tone={status.tone}>{status.label}</Badge>
                </span>
              </div>
              <span className="text-fg-muted">
                {p.status === "published" || p.status === "posted_by_person"
                  ? `Posted ${p.published_at ? inZone(p.published_at, timeZone) : ""}`
                  : inZone(p.scheduled_at, timeZone)}
              </span>
              {p.mode === "assisted" && p.mode_reason ? <span className="text-fg-muted">{p.mode_reason}</span> : null}
              {p.reason ? <span data-testid="publication-reason">{p.reason}</span> : null}
              {p.url ? (
                <a className="text-accent hover:underline" href={p.url} target="_blank" rel="noreferrer">
                  {p.status === "posted_by_person" ? "Open the post (not verified)" : "Open the post"}
                </a>
              ) : null}
              {canPublish && p.status === "awaiting_person" ? (
                <ActionForm
                  action={markPosted.bind(null, org, brand, adaptation.id, p.id)}
                  submitLabel="Mark as posted"
                >
                  <Field id={`url-${p.id}`} label="Link to the post">
                    <Input id={`url-${p.id}`} name="url" type="url" required placeholder="https://" />
                  </Field>
                </ActionForm>
              ) : null}
              {canPublish && RESCHEDULABLE.has(p.status) ? (
                <ActionForm
                  action={reschedulePublication.bind(null, org, brand, adaptation.id, p.id, timeZone)}
                  submitLabel={p.status === "held" ? "Try again at" : "Move"}
                  variant="secondary"
                >
                  <Field id={`when-${p.id}`} label={`New time (${timeZone})`}>
                    <Input
                      id={`when-${p.id}`}
                      name="scheduled_local"
                      type="datetime-local"
                      required
                      defaultValue={localInput(p.scheduled_at, timeZone)}
                    />
                  </Field>
                </ActionForm>
              ) : null}
              {canPublish && CANCELLABLE.has(p.status) ? (
                <ActionForm
                  action={cancelPublication.bind(null, org, brand, adaptation.id, p.id)}
                  submitLabel="Cancel"
                  variant="secondary"
                />
              ) : null}
            </li>
          );
        })}
      </ul>
      {canPublish && adaptation.status === "approved" ? (
        <ActionForm
          action={schedulePublication.bind(null, org, brand, adaptation.id, timeZone)}
          submitLabel="Schedule"
          className="border-t border-border pt-3"
        >
          <Field id="destination" label="Where">
            <Select id="destination" name="integration_account_id" defaultValue={choices[0]?.value ?? ""}>
              {choices.map((c) => (
                <option key={c.value || "by-hand"} value={c.value}>
                  {c.label}
                </option>
              ))}
            </Select>
          </Field>
          {choices
            .filter((c) => c.mode === "assisted" && c.reason)
            .map((c) => (
              <p key={c.value} className="text-[12px] text-fg-muted">
                {c.label.split(":")[0]}: {c.reason}
              </p>
            ))}
          <Field
            id="scheduled_local"
            label={`When (${timeZone})`}
            hint="Leave empty for the calendar's time. QA and the Action Gateway check it again at that time."
          >
            <Input id="scheduled_local" name="scheduled_local" type="datetime-local" />
          </Field>
        </ActionForm>
      ) : null}
    </Card>
  );
}

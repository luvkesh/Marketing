import { Badge, Card, Field, FieldGroup, Input, PageHeader, Select, Textarea } from "@mos/ui";
import Link from "next/link";

import { ActionForm } from "@/components/action-form";
import { BackLink } from "@/components/back-link";
import { api, data } from "@/lib/api";
import { brandTimeZone } from "@/lib/brand-time";
import { FORMATS, FORMAT_LABEL, STATUS_LABEL, STATUS_TONE, plannedDay } from "@/lib/video-maker";
import { todayIn } from "@/lib/when";

import { makeWeek, planWeek } from "../actions";

const DAYS = 7;
const WEEK_FORMATS = new Set(["shorts", "reel", "tiktok", "linkedin"]);

function nextDay(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

/** A week of talking videos from scripts (ADR-045): one a day, in the person's face and voice. */
export default async function VideoWeek({ params }: { params: Promise<{ org: string; brand: string }> }) {
  const { org, brand } = await params;
  const base = `/o/${org}/b/${brand}/videos`;
  const client = await api(`${base}/week`);
  const path = { org_id: org, brand_id: brand };
  const [people, setup, projects, options, zone] = await Promise.all([
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/presenters", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/starring-you", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-projects", { params: { path } }).then((r) => data(r)),
    client.GET("/api/v1/orgs/{org_id}/brands/{brand_id}/video-maker/options", { params: { path } }).then((r) => data(r)),
    brandTimeZone(org, brand),
  ]);
  const today = todayIn(zone);
  const active = people.filter((p) => p.status === "active");
  const chosen = setup.mine?.id ?? active[0]?.id ?? "";
  const planned = projects
    .filter((p) => p.planned_for && p.planned_for >= today)
    .sort((a, b) => (a.planned_for ?? "").localeCompare(b.planned_for ?? ""));
  const waiting = planned.filter((p) => p.status === "draft" || p.status === "failed");
  return (
    <>
      <PageHeader
        title="A week of videos"
        description="Write what you will say, one script a day. Each becomes a finished video of you talking, with captions and a cover, cut for every place you post."
        actions={
          <BackLink className="text-[0.8125rem] text-accent hover:underline" href={base}>
            Video maker
          </BackLink>
        }
      />
      <div className="flex flex-col gap-5">
        {active.length === 0 ? (
          <Card>
            <p className="text-sm">
              First add yourself in{" "}
              <Link className="text-accent hover:underline" href={`${base}/starring-you`}>
                Starring You
              </Link>{" "}
              (your face and your voice), or a person in{" "}
              <Link className="text-accent hover:underline" href={`${base}/people`}>
                People in your videos
              </Link>
              .
            </p>
          </Card>
        ) : (
          <ActionForm action={planWeek.bind(null, org, brand)} submitLabel="Plan the week" pendingLabel="Planning…">
            <div className="flex flex-col gap-5">
              <FieldGroup title="Who and where">
                <Field id="presenter_id" label="Who is in the videos">
                  <Select id="presenter_id" name="presenter_id" defaultValue={chosen}>
                    {active.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                        {p.own_voice ? " (your face and voice)" : ""}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="language" label="Language of the scripts">
                  <Select id="language" name="language" defaultValue="en-IN">
                    {options.languages.map((l) => (
                      <option key={l.id} value={l.id}>
                        {l.label}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="start_on" label="First day">
                  <Input id="start_on" name="start_on" type="date" min={today} defaultValue={nextDay(today)} required />
                </Field>
                <fieldset className="flex flex-col gap-2">
                  <legend className="text-[0.8125rem] font-medium text-fg">Sizes</legend>
                  <div className="flex flex-wrap gap-4">
                    {FORMATS.map((f) => (
                      <label key={f} className="flex items-center gap-2 text-sm">
                        <input type="checkbox" name="formats" value={f} defaultChecked={WEEK_FORMATS.has(f)} /> {FORMAT_LABEL[f]}
                      </label>
                    ))}
                  </div>
                </fieldset>
              </FieldGroup>
              <FieldGroup
                title="Your scripts"
                description="Up to 60 seconds each, about 150 words. Start with the line that makes people stop; end with what they should do. Leave a day empty to skip it."
              >
                {Array.from({ length: DAYS }, (_, i) => (
                  <Field key={i} id={`script_${i}`} label={`Day ${i + 1}`}>
                    <Textarea id={`script_${i}`} name="script" rows={3} maxLength={1200} />
                  </Field>
                ))}
              </FieldGroup>
            </div>
          </ActionForm>
        )}

        {planned.length ? (
          <section className="flex flex-col gap-3" aria-labelledby="planned-week">
            <h2 id="planned-week" className="text-[0.9375rem] font-semibold text-fg">
              Planned
            </h2>
            <ul className="grid gap-3" data-testid="planned-week">
              {planned.map((p) => (
                <li key={p.id}>
                  <Card className="flex flex-wrap items-center justify-between gap-3">
                    <span className="flex min-w-0 flex-col gap-1">
                      <span className="text-[0.8125rem] text-fg-muted">{p.planned_for ? plannedDay(p.planned_for) : null}</span>
                      <Link className="font-medium text-fg hover:underline wrap-anywhere" href={`${base}/${p.id}`}>
                        {p.title}
                      </Link>
                      <span className="text-[0.8125rem] text-fg-muted">
                        {p.seconds} s · {p.formats.map((f) => FORMAT_LABEL[f]).join(", ")}
                      </span>
                    </span>
                    <Badge tone={STATUS_TONE[p.status]}>{STATUS_LABEL[p.status]}</Badge>
                  </Card>
                </li>
              ))}
            </ul>
            {waiting.length ? (
              <ActionForm
                action={makeWeek.bind(null, org, brand)}
                submitLabel={`Make ${waiting.length === 1 ? "it" : `all ${waiting.length}`}`}
                pendingLabel="Starting…"
              >
                {waiting.map((p) => (
                  <input key={p.id} type="hidden" name="project_id" value={p.id} />
                ))}
                <p className="text-[0.8125rem] text-fg-muted">
                  Each video is checked and priced on its own page; open one to change a shot or the words on screen first.
                </p>
              </ActionForm>
            ) : null}
          </section>
        ) : null}
      </div>
    </>
  );
}

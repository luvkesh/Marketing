"use client";

import {
  Button,
  cn,
  Disclosure,
  FadeIn,
  Field,
  InlineAlert,
  Input,
  Segmented,
  Select,
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
  Textarea,
  usePlace,
} from "@mos/ui";
import { ArrowLeft, Pencil, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { FormState } from "@/lib/form";
import {
  type Cadence,
  cadenceSentence,
  CHOICE,
  DEFAULT_TIME,
  type KindKey,
  hhmm,
  isTimeZone,
  KIND_LABEL,
  LAST_DAY_OF_MONTH,
  MAX_KPIS,
  PERIOD_CHOICE,
  type Task,
  timeChoices,
  WEEKDAYS,
  zoneChoices,
} from "@/lib/scheduled-tasks";
import { categoryName } from "@/lib/kpi-names";

import { type ArtName, CADENCE_ART } from "@/lib/art";

import { ActionForm } from "./action-form";
import { Art } from "./art";
import { GlossaryTerm } from "./glossary-term";

const ICON: Record<KindKey, ArtName> = {
  results_report: "chart-column",
  trend_check: "trending-up",
  research_question: "lightbulb",
  weekly_review: "list-checks",
  ai_search_check: "bot",
  approval_digest: "mail",
  daily_grow: "scroll-text",
};

const CADENCE_LABEL: Record<Cadence, string> = { daily: "Every day", weekly: "Every week", monthly: "Every month" };

export interface KpiChoice {
  key: string;
  label: string;
  category: string;
}

/**
 * "New scheduled task" in a side panel: first one of three plain choices, then only the
 * fields that choice needs and a simple schedule (every day, every week on a day, every
 * month on a day, at a time in a time zone), with a sentence saying when it will run.
 * Naming it, the period a summary covers and which numbers it shows wait under "More
 * options".
 */
export function NewScheduledTask({
  action,
  kinds,
  kpis,
  timezone,
  consoles,
  full,
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  /** Only the kinds this person may set up. */
  kinds: readonly KindKey[];
  kpis: readonly KpiChoice[];
  /** The brand's time zone, prefilled. */
  timezone: string;
  /** The brand's Search Console sources, for a trend check. */
  consoles: readonly { id: string; name: string }[];
  /** The brand already has the most active tasks it may have. */
  full: boolean;
}) {
  // Open, and the kind chosen, are kept in the address (`#sheet=new-task&task=…`), so a
  // Refresh comes back to the same step (packages/ui place.ts).
  // The panel's own state says whether it is open (the address forgets a panel once its form
  // saves, and this one stays to show what was scheduled); the address opens it on arrival.
  const [sheet, setSheet] = usePlace("sheet");
  const [kept, setKept] = usePlace("task");
  const [open, setOpenState] = useState(false);
  // Opened by the address (the server never sees it, so this follows the first paint).
  const [seen, setSeen] = useState(sheet);
  if (sheet !== seen) {
    setSeen(sheet);
    if (sheet === "new-task") setOpenState(true);
  }
  const setOpen = (next: boolean) => {
    setOpenState(next);
    if (next) setSheet("new-task");
    else if (sheet === "new-task") setSheet(null);
  };
  const kind = (kinds as readonly string[]).includes(kept) ? (kept as KindKey) : null;
  const setKind = (next: KindKey | null) => setKept(next);
  const [done, setDone] = useState<string | null>(null);
  // Choosing (or going back) removes the pressed button: focus moves to the new step's first
  // control instead of falling back to the whole panel.
  const step = useRef<HTMLDivElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    if (!moved.current) return;
    moved.current = false;
    step.current?.querySelector<HTMLElement>("button, input, select, textarea, a[href]")?.focus();
  }, [kind, done]);
  const start = () => {
    setKind(null);
    setDone(null);
  };
  const choose = (next: KindKey | null) => {
    moved.current = true;
    if (next) setKind(next);
    else start();
  };
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) setDone(null);
        else start();
      }}
    >
      <SheetTrigger asChild>
        <Button type="button">
          <Plus aria-hidden="true" />
          New scheduled task
        </Button>
      </SheetTrigger>
      <SheetContent className="w-[min(100vw,32rem)]">
        <SheetHeader>
          <SheetTitle>New scheduled task</SheetTitle>
          <SheetDescription>
            {kind ? CHOICE[kind].title : "Choose what should happen. You pick when next."}
          </SheetDescription>
        </SheetHeader>
        <div ref={step} className="flex flex-col gap-4 px-5 pb-6">
          {done ? (
            <FadeIn className="flex flex-col gap-4">
              <InlineAlert tone="success" title={done} />
              <div className="flex flex-wrap gap-2">
                <Button type="button" variant="secondary" onClick={() => choose(null)}>
                  Set up another
                </Button>
                <SheetClose asChild>
                  <Button type="button">Close</Button>
                </SheetClose>
              </div>
            </FadeIn>
          ) : full ? (
            <InlineAlert tone="warning" title="This brand has 20 active scheduled tasks, the most it can have">
              Pause or remove one first.
            </InlineAlert>
          ) : kind === null ? (
            <ul className="flex flex-col gap-2" aria-label="What to schedule">
              {kinds.map((k) => {
                return (
                  <li key={k}>
                    <button
                      type="button"
                      onClick={() => choose(k)}
                      className={cn(
                        "flex w-full items-center gap-4 rounded-[20px] border border-border/70 bg-surface-raised p-4 text-left shadow-xs",
                        "transition-[transform,border-color,background-color,box-shadow] duration-200 ease-soft motion-reduce:transition-none",
                        "hover:-translate-y-0.5 hover:border-accent/40 hover:shadow-md motion-reduce:hover:translate-y-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
                      )}
                    >
                      <Art name={ICON[k]} size={44} className="shrink-0" />
                      <span className="flex flex-col gap-0.5">
                        <span className="text-sm font-medium">{CHOICE[k].title}</span>
                        <span className="text-[0.8125rem] text-fg-muted">{CHOICE[k].detail}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <FadeIn key={kind} className="flex flex-col gap-4">
              <div>
                <Button type="button" variant="link" onClick={() => choose(null)} className="text-[0.8125rem]">
                  <ArrowLeft aria-hidden="true" />
                  Choose something else
                </Button>
              </div>
              <TaskForm
                action={action}
                kind={kind}
                kpis={kpis}
                timezone={timezone}
                consoles={consoles}
                onDone={(message) => setDone(message)}
              />
            </FadeIn>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

/**
 * "Edit" on a task card: the same form in a side panel, filled in with the task's own
 * choices. Its kind, the person it runs as, its runs and its reports stay.
 */
export function EditScheduledTask({
  action,
  task,
  kpis,
  consoles,
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  task: Task;
  kpis: readonly KpiChoice[];
  consoles: readonly { id: string; name: string }[];
}) {
  const [sheet, setSheet] = usePlace("sheet");
  const here = `edit-task-${task.id}`;
  const [open, setOpenState] = useState(false);
  // Opened by the address (the server never sees it, so this follows the first paint).
  const [seen, setSeen] = useState(sheet);
  if (sheet !== seen) {
    setSeen(sheet);
    if (sheet === here) setOpenState(true);
  }
  const setOpen = (next: boolean) => {
    setOpenState(next);
    if (next) setSheet(here);
    else if (sheet === here) setSheet(null);
  };
  const [done, setDone] = useState<string | null>(null);
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) setDone(null);
      }}
    >
      <SheetTrigger asChild>
        <Button type="button" variant="secondary" aria-label={`Edit ${task.title}`}>
          <Pencil aria-hidden="true" />
          Edit
        </Button>
      </SheetTrigger>
      <SheetContent className="w-[min(100vw,32rem)]">
        <SheetHeader>
          <SheetTitle>Edit scheduled task</SheetTitle>
          <SheetDescription>
            {KIND_LABEL[task.kind]}: change when it runs and what it does. Its past runs and reports stay with it.
          </SheetDescription>
        </SheetHeader>
        <div className="flex flex-col gap-4 px-5 pb-6">
          {done ? (
            <FadeIn className="flex flex-col gap-4">
              <InlineAlert tone="success" title={done} />
              <div>
                <SheetClose asChild>
                  <Button type="button">Close</Button>
                </SheetClose>
              </div>
            </FadeIn>
          ) : (
            <TaskForm
              action={action}
              kind={task.kind}
              kpis={kpis}
              timezone={task.timezone}
              consoles={consoles}
              initial={task}
              onDone={(message) => setDone(message)}
            />
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

interface Options {
  title: string;
  period: keyof typeof PERIOD_CHOICE;
  kpis: readonly string[];
}

/** What an existing task already chose, for the "More options" part of its form. */
function optionsOf(task: Task | undefined): Options {
  if (!task) return { title: "", period: "", kpis: [] };
  const p = task.params;
  return {
    title: task.title,
    period: p.period === "week" || p.period === "month" ? p.period : "",
    kpis: Array.isArray(p.kpis) ? p.kpis.map(String) : [],
  };
}

/**
 * The form for one kind. "More options" may be closed again before saving, so what was
 * chosen there is kept here and sent from hidden fields, not from the folded controls.
 */
function TaskForm({
  action,
  kind,
  kpis,
  timezone,
  consoles,
  initial,
  onDone,
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  kind: KindKey;
  kpis: readonly KpiChoice[];
  timezone: string;
  consoles: readonly { id: string; name: string }[];
  /** Editing: the task as it is. */
  initial?: Task;
  onDone: (message: string) => void;
}) {
  const [options, setOptions] = useState<Options>(() => optionsOf(initial));
  const report = kind === "results_report";
  return (
    <ActionForm
      action={action}
      submitLabel={initial ? "Save changes" : "Schedule it"}
      pendingLabel={initial ? "Saving…" : "Scheduling…"}
      onSuccess={(state) => onDone(state.ok ?? (initial ? "Saved." : "Scheduled."))}
    >
      <input type="hidden" name="kind" value={kind} />
      <input type="hidden" name="title" value={options.title} />
      {initial ? <input type="hidden" name="title_was" value={initial.title} /> : null}
      {report ? <input type="hidden" name="period" value={options.period} /> : null}
      {report ? options.kpis.map((k) => <input key={k} type="hidden" name="kpis" value={k} />) : null}
      <KindFields kind={kind} consoles={consoles} params={initial?.params} />
      <When timezone={timezone} initial={initial} />
      <Disclosure label="More options" openLabel="Fewer options">
        <div className="flex flex-col gap-4">
          <Field
            id="title"
            label={initial ? "Name" : "Name (optional)"}
            hint={initial ? "Leave as it is to keep it." : "Leave empty for a name from what it does."}
          >
            <Input
              id="title"
              value={options.title}
              onChange={(e) => setOptions({ ...options, title: e.target.value })}
              maxLength={200}
            />
          </Field>
          {report ? <ReportOptions kpis={kpis} options={options} onChange={setOptions} /> : null}
        </div>
      </Disclosure>
    </ActionForm>
  );
}

function KindFields({
  kind,
  consoles,
  params,
}: {
  kind: KindKey;
  consoles: readonly { id: string; name: string }[];
  /** Editing: the task's own parameters. */
  params?: Task["params"];
}) {
  if (kind === "research_question") {
    return (
      <Field id="question" label="Question" hint="About your market, competitors or customers. Asked again each time it runs.">
        <Textarea
          id="question"
          name="question"
          rows={3}
          required
          minLength={3}
          maxLength={500}
          defaultValue={typeof params?.question === "string" ? params.question : undefined}
        />
      </Field>
    );
  }
  if (kind === "trend_check") {
    if (consoles.length === 0) {
      return (
        <InlineAlert tone="warning" title="No Google search account is connected yet">
          It reads your <GlossaryTerm id="search_console">Google search numbers</GlossaryTerm>. Until an account is
          connected under Connected accounts, each check is skipped with that reason.
        </InlineAlert>
      );
    }
    if (consoles.length === 1) {
      return (
        <p className="text-[0.8125rem] text-fg-muted">
          It reads the <GlossaryTerm id="search_console">Google search numbers</GlossaryTerm> of {consoles[0]?.name}.
        </p>
      );
    }
    return (
      <Field id="data_source_id" label="Google search account" hint="Several are connected, so choose the one to read.">
        <Select
          id="data_source_id"
          name="data_source_id"
          defaultValue={
            typeof params?.data_source_id === "string" && consoles.some((c) => c.id === params.data_source_id)
              ? params.data_source_id
              : consoles[0]?.id
          }
        >
          {consoles.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </Select>
      </Field>
    );
  }
  return (
    <p className="text-[0.8125rem] text-fg-muted">
      It shows the numbers your goals track, or times shown, engagement and engaged visits when no goal tracks any. Each
      number is worked out the same way as on Results, and a missing one says why instead of showing zero.
    </p>
  );
}

/**
 * How often, on which day, at what time, in which time zone, and the sentence it makes. The
 * time and the zone are choices from lists, in 24-hour time like every sentence on the page,
 * so the preview never shows a zone the API would then refuse.
 */
function When({ timezone: brandZone, initial }: { timezone: string; initial?: Task }) {
  const [cadence, setCadence] = useState<Cadence>(initial?.cadence ?? "weekly");
  const [weekday, setWeekday] = useState(initial?.weekday ?? 1);
  const [day, setDay] = useState(initial?.day_of_month ?? 1);
  const [time, setTime] = useState(initial ? hhmm(initial.time_of_day) : DEFAULT_TIME);
  const [zone, setZone] = useState(isTimeZone(brandZone) ? brandZone : "UTC");
  const [zones] = useState(() => zoneChoices(brandZone, initial?.timezone));
  const [times] = useState(() => timeChoices(initial?.time_of_day));
  const sentence = cadenceSentence({
    cadence,
    time_of_day: time || DEFAULT_TIME,
    timezone: zone,
    weekday,
    day_of_month: day,
  });
  return (
    <fieldset className="flex flex-col gap-3">
      <Segmented
        name="cadence"
        legend="When it runs"
        value={cadence}
        onValueChange={(c) => setCadence(c as Cadence)}
        options={(Object.keys(CADENCE_LABEL) as Cadence[]).map((c) => ({
          value: c,
          label: CADENCE_LABEL[c],
          icon: <Art name={CADENCE_ART[c] ?? "calendar"} size={24} />,
        }))}
      />
      <div className="grid grid-cols-2 gap-3">
        {cadence === "weekly" ? (
          <Field id="weekday" label="On">
            <Select id="weekday" name="weekday" value={weekday} onChange={(e) => setWeekday(Number(e.target.value))}>
              {WEEKDAYS.map((name, i) => (
                <option key={name} value={i + 1}>
                  {name}
                </option>
              ))}
            </Select>
          </Field>
        ) : cadence === "monthly" ? (
          <Field id="day_of_month" label="On day" hint={`1 to ${LAST_DAY_OF_MONTH}, so no month is skipped.`}>
            <Select id="day_of_month" name="day_of_month" value={day} onChange={(e) => setDay(Number(e.target.value))}>
              {Array.from({ length: LAST_DAY_OF_MONTH }, (_, i) => i + 1).map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </Select>
          </Field>
        ) : null}
        <Field id="time_of_day" label="At">
          <Select id="time_of_day" name="time_of_day" required value={time} onChange={(e) => setTime(e.target.value)}>
            {times.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <Field
        id="timezone"
        label="Time zone"
        hint={`${initial ? "The task's" : "The brand's"} time zone to start. Clock changes are handled: 09:00 stays 09:00.`}
      >
        <Select id="timezone" name="timezone" value={zone} onChange={(e) => setZone(e.target.value)}>
          {zones.map((g) => (
            <optgroup key={g.region} label={g.region}>
              {g.zones.map((z) => (
                <option key={z.value} value={z.value}>
                  {z.label}
                </option>
              ))}
            </optgroup>
          ))}
        </Select>
      </Field>
      <p aria-live="polite" className="rounded-md bg-accent-soft px-3 py-2 text-[0.8125rem]">
        It will run <span className="font-medium">{sentence}</span>.
      </p>
    </fieldset>
  );
}

/** Which period a summary covers and which numbers it shows (at most 12). */
function ReportOptions({
  kpis,
  options,
  onChange,
}: {
  kpis: readonly KpiChoice[];
  options: Options;
  onChange: (next: Options) => void;
}) {
  const chosen = new Set(options.kpis);
  const categories = [...new Set(kpis.map((k) => k.category))];
  return (
    <>
      <Field id="period" label="Covers">
        <Select
          id="period"
          value={options.period}
          onChange={(e) => onChange({ ...options, period: e.target.value as Options["period"] })}
        >
          {(Object.keys(PERIOD_CHOICE) as Options["period"][]).map((p) => (
            <option key={p} value={p}>
              {PERIOD_CHOICE[p]}
            </option>
          ))}
        </Select>
      </Field>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-[0.8125rem] font-medium">Numbers to show</legend>
        <p className="text-[0.75rem] text-fg-muted">
          Leave all unticked for the numbers your goals track. {chosen.size} of {MAX_KPIS} chosen.
        </p>
        <div className="flex max-h-72 flex-col gap-3 overflow-y-auto rounded-md border border-border p-3">
          {categories.map((category) => (
            <div key={category} role="group" aria-label={categoryName(category)} className="flex flex-col gap-1.5">
              <p aria-hidden="true" className="text-[0.75rem] font-medium text-fg-muted">
                {categoryName(category)}
              </p>
              {kpis
                .filter((k) => k.category === category)
                .map((k) => {
                  const on = chosen.has(k.key);
                  return (
                    <label key={k.key} className="flex items-start gap-2 text-[0.8125rem]">
                      <input
                        type="checkbox"
                        checked={on}
                        disabled={!on && chosen.size >= MAX_KPIS}
                        onChange={() =>
                          onChange({
                            ...options,
                            kpis: on ? options.kpis.filter((x) => x !== k.key) : [...options.kpis, k.key],
                          })
                        }
                        className="mt-0.5"
                      />
                      <span>{k.label}</span>
                    </label>
                  );
                })}
            </div>
          ))}
        </div>
      </fieldset>
    </>
  );
}

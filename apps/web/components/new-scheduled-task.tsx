"use client";

import {
  Button,
  cn,
  Disclosure,
  FadeIn,
  Field,
  InlineAlert,
  Input,
  Select,
  Sheet,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
  Textarea,
} from "@mos/ui";
import { ArrowLeft, CalendarCheck, ChartColumn, MailCheck, MessageCircleQuestion, Plus, TrendingUp, type LucideIcon } from "lucide-react";
import { useState } from "react";

import type { FormState } from "@/lib/form";
import {
  type Cadence,
  cadenceSentence,
  CHOICE,
  DEFAULT_TIME,
  type KindKey,
  LAST_DAY_OF_MONTH,
  MAX_KPIS,
  PERIOD_CHOICE,
  WEEKDAYS,
} from "@/lib/scheduled-tasks";

import { ActionForm } from "./action-form";
import { GlossaryTerm } from "./glossary-term";

const ICON: Record<KindKey, LucideIcon> = {
  results_report: ChartColumn,
  trend_check: TrendingUp,
  research_question: MessageCircleQuestion,
  weekly_review: CalendarCheck,
  approval_digest: MailCheck,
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
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<KindKey | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const start = () => {
    setKind(null);
    setDone(null);
  };
  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) start();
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
        <div className="flex flex-col gap-4 px-5 pb-6">
          {done ? (
            <FadeIn className="flex flex-col gap-4">
              <InlineAlert tone="success" title={done} />
              <div className="flex flex-wrap gap-2">
                <Button type="button" variant="secondary" onClick={start}>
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
                const Icon = ICON[k];
                return (
                  <li key={k}>
                    <button
                      type="button"
                      onClick={() => setKind(k)}
                      className={cn(
                        "flex w-full items-start gap-3 rounded-lg border border-border bg-surface p-4 text-left shadow-xs",
                        "transition-[border-color,background-color,box-shadow] duration-150 ease-soft",
                        "hover:border-accent/40 hover:bg-accent-soft focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-focus/40",
                      )}
                    >
                      <span className="mt-0.5 inline-flex size-8 shrink-0 items-center justify-center rounded-md bg-accent-soft text-accent">
                        <Icon aria-hidden="true" className="size-4" />
                      </span>
                      <span className="flex flex-col gap-0.5">
                        <span className="text-sm font-medium">{CHOICE[k].title}</span>
                        <span className="text-[13px] text-fg-muted">{CHOICE[k].detail}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <FadeIn key={kind} className="flex flex-col gap-4">
              <div>
                <Button type="button" variant="link" onClick={start} className="text-[13px]">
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

interface Options {
  title: string;
  period: keyof typeof PERIOD_CHOICE;
  kpis: readonly string[];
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
  onDone,
}: {
  action: (state: FormState, formData: FormData) => Promise<FormState>;
  kind: KindKey;
  kpis: readonly KpiChoice[];
  timezone: string;
  consoles: readonly { id: string; name: string }[];
  onDone: (message: string) => void;
}) {
  const [options, setOptions] = useState<Options>({ title: "", period: "", kpis: [] });
  const report = kind === "results_report";
  return (
    <ActionForm
      action={action}
      submitLabel="Schedule it"
      pendingLabel="Scheduling…"
      onSuccess={(state) => onDone(state.ok ?? "Scheduled.")}
    >
      <input type="hidden" name="kind" value={kind} />
      <input type="hidden" name="title" value={options.title} />
      {report ? <input type="hidden" name="period" value={options.period} /> : null}
      {report ? options.kpis.map((k) => <input key={k} type="hidden" name="kpis" value={k} />) : null}
      <KindFields kind={kind} consoles={consoles} />
      <When timezone={timezone} />
      <Disclosure label="More options" openLabel="Fewer options">
        <div className="flex flex-col gap-4">
          <Field id="title" label="Name (optional)" hint="Leave empty for a name from what it does.">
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

function KindFields({ kind, consoles }: { kind: KindKey; consoles: readonly { id: string; name: string }[] }) {
  if (kind === "research_question") {
    return (
      <Field id="question" label="Question" hint="About your market, competitors or customers. Asked again each time it runs.">
        <Textarea id="question" name="question" rows={3} required minLength={3} maxLength={500} />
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
        <p className="text-[13px] text-fg-muted">
          It reads the <GlossaryTerm id="search_console">Google search numbers</GlossaryTerm> of {consoles[0]?.name}.
        </p>
      );
    }
    return (
      <Field id="data_source_id" label="Google search account" hint="Several are connected, so choose the one to read.">
        <Select id="data_source_id" name="data_source_id" defaultValue={consoles[0]?.id}>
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
    <p className="text-[13px] text-fg-muted">
      It shows the numbers your goals track, or times shown, engagement and engaged visits when no goal tracks any. Each
      number is worked out the same way as on Results, and a missing one says why instead of showing zero.
    </p>
  );
}

/** How often, on which day, at what time, in which time zone, and the sentence it makes. */
function When({ timezone: brandZone }: { timezone: string }) {
  const [cadence, setCadence] = useState<Cadence>("weekly");
  const [weekday, setWeekday] = useState(1);
  const [day, setDay] = useState(1);
  const [time, setTime] = useState(DEFAULT_TIME);
  const [zone, setZone] = useState(brandZone);
  const sentence = cadenceSentence({
    cadence,
    time_of_day: time || DEFAULT_TIME,
    timezone: zone.trim() || brandZone,
    weekday,
    day_of_month: day,
  });
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1 text-[13px] font-medium">When it runs</legend>
      <div className="inline-flex w-fit rounded-md border border-border bg-surface-muted p-0.5">
        {(Object.keys(CADENCE_LABEL) as Cadence[]).map((c) => (
          <label
            key={c}
            className={cn(
              "cursor-pointer rounded-[5px] px-3 py-1.5 text-[13px] font-medium transition-[background-color,color,box-shadow] duration-150 ease-soft",
              "has-[:focus-visible]:ring-[3px] has-[:focus-visible]:ring-focus/40",
              cadence === c ? "bg-surface-raised text-fg shadow-xs" : "text-fg-muted hover:text-fg",
            )}
          >
            <input
              type="radio"
              name="cadence"
              value={c}
              checked={cadence === c}
              onChange={() => setCadence(c)}
              className="sr-only"
            />
            {CADENCE_LABEL[c]}
          </label>
        ))}
      </div>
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
          <Input id="time_of_day" name="time_of_day" type="time" required value={time} onChange={(e) => setTime(e.target.value)} />
        </Field>
      </div>
      <Field id="timezone" label="Time zone" hint="The brand's time zone. Clock changes are handled: 09:00 stays 09:00.">
        <Input id="timezone" name="timezone" value={zone} onChange={(e) => setZone(e.target.value)} maxLength={64} spellCheck={false} />
      </Field>
      <p aria-live="polite" className="rounded-md bg-accent-soft px-3 py-2 text-[13px]">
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
        <legend className="mb-1 text-[13px] font-medium">Numbers to show</legend>
        <p className="text-[12px] text-fg-muted">
          Leave all unticked for the numbers your goals track. {chosen.size} of {MAX_KPIS} chosen.
        </p>
        <div className="flex max-h-72 flex-col gap-3 overflow-y-auto rounded-md border border-border p-3">
          {categories.map((category) => (
            <div key={category} role="group" aria-label={category.replaceAll("_", " ")} className="flex flex-col gap-1.5">
              <p aria-hidden="true" className="text-[12px] font-medium tracking-wide text-fg-muted uppercase">
                {category.replaceAll("_", " ")}
              </p>
              {kpis
                .filter((k) => k.category === category)
                .map((k) => {
                  const on = chosen.has(k.key);
                  return (
                    <label key={k.key} className="flex items-start gap-2 text-[13px]">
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

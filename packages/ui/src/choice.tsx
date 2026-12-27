import { Check } from "lucide-react";
import { type ChangeEvent, type ComponentProps, type ReactNode, useId } from "react";

import { cn } from "./cn";

/**
 * The form kit (owner, 2026-12-19: forms should look like icloud.com and every option should
 * carry its own picture). Three parts:
 *
 * - `FieldGroup`: a glass panel that holds one step or topic of a form, with a picture and a title.
 * - `OptionTiles`: a choice shown as large tiles, each with a picture, a name and a line of help.
 * - `Segmented`: a short choice shown as a pill switcher, each option with an optional picture.
 *
 * Every option is a real radio button or checkbox under the styling, so a plain `<form>` posts
 * them without JavaScript, arrow keys move between radios, and tests can `getByRole("radio")`.
 * The chosen look comes from CSS `:has(:checked)`, so none of this needs "use client".
 *
 * `icon` is any node. In the web app pass `<Art name="…" size={40} />` (the gold and emerald 3D
 * set); it is decoration, so the label must carry the meaning.
 */
export type ChoiceOption = {
  value: string;
  label: string;
  /** One short line under the label. */
  hint?: string;
  icon?: ReactNode;
  disabled?: boolean;
};

type ChoiceProps = {
  /** The form field name the choice posts under. */
  name: string;
  /** What is being chosen. Always given; `hideLegend` keeps it for screen readers only. */
  legend: string;
  hideLegend?: boolean;
  options: readonly ChoiceOption[];
  /** Chosen value(s) when the parent holds the state; pair it with `onValueChange`. */
  value?: string | readonly string[];
  /** Chosen value(s) at first paint when the form holds the state. */
  defaultValue?: string | readonly string[];
  onValueChange?: (value: string, checked: boolean) => void;
  required?: boolean;
  className?: string;
};

function chosen(value: string | readonly string[] | undefined, option: string): boolean | undefined {
  if (value === undefined) return undefined;
  return typeof value === "string" ? value === option : value.includes(option);
}

function inputProps(
  { name, value, defaultValue, onValueChange, required }: ChoiceProps,
  option: ChoiceOption,
  multiple: boolean,
) {
  const controlled = chosen(value, option.value);
  return {
    type: multiple ? ("checkbox" as const) : ("radio" as const),
    name,
    value: option.value,
    disabled: option.disabled,
    required: required && !multiple,
    ...(controlled === undefined
      ? { defaultChecked: chosen(defaultValue, option.value) ?? false }
      : { checked: controlled }),
    onChange:
      onValueChange || controlled !== undefined
        ? (e: ChangeEvent<HTMLInputElement>) => onValueChange?.(option.value, e.target.checked)
        : undefined,
  };
}

/** A glass panel for one part of a form: picture, title, one line of help, then the fields. */
export function FieldGroup({
  title,
  description,
  icon,
  children,
  className,
  ...props
}: Omit<ComponentProps<"div">, "title"> & { title: string; description?: string; icon?: ReactNode }) {
  const id = useId();
  return (
    <div
      role="group"
      data-slot="field-group"
      aria-labelledby={`${id}-title`}
      aria-describedby={description ? `${id}-description` : undefined}
      className={cn("mos-glass flex flex-col gap-5 p-5 sm:p-6", className)}
      {...props}
    >
      <div className="flex items-center gap-4">
        {icon ? (
          <span aria-hidden="true" className="flex size-12 shrink-0 items-center justify-center [&>img]:size-full">
            {icon}
          </span>
        ) : null}
        <div className="min-w-0">
          <p id={`${id}-title`} className="text-[17px] font-semibold tracking-tight text-fg">
            {title}
          </p>
          {description ? (
            <p id={`${id}-description`} className="text-sm text-fg-muted">
              {description}
            </p>
          ) : null}
        </div>
      </div>
      {children}
    </div>
  );
}

/**
 * Columns for a set of tiles, chosen from how many there are and how wide the set is (a
 * container query), so rows come out even: 4 tiles go 2 + 2 or in one row, never 3 + 1, and 5
 * go in one row or 3 + 2, never 4 + 1. Other counts fill the width.
 */
const TILE_COLUMNS: Record<number, string> = {
  // The breakpoints are where tiles of 10.5rem (and 0.75rem gaps) fit, as before.
  2: "grid-cols-1 @[21.75rem]:grid-cols-2",
  3: "grid-cols-1 @[21.75rem]:grid-cols-2 @[33rem]:grid-cols-3",
  4: "grid-cols-1 @[21.75rem]:grid-cols-2 @[44.25rem]:grid-cols-4",
  5: "grid-cols-1 @[21.75rem]:grid-cols-2 @[33rem]:grid-cols-3 @[55.5rem]:grid-cols-5",
  6: "grid-cols-1 @[21.75rem]:grid-cols-2 @[33rem]:grid-cols-3",
};
const TILE_FILL = "grid-cols-[repeat(auto-fill,minmax(10.5rem,1fr))]";

/** Large tiles to choose from: one (radio buttons) or, with `multiple`, several (checkboxes). */
export function OptionTiles({ multiple = false, ...props }: ChoiceProps & { multiple?: boolean }) {
  const { legend, hideLegend, options, className } = props;
  const id = useId();
  return (
    <div
      role={multiple ? "group" : "radiogroup"}
      data-slot="option-tiles"
      aria-labelledby={`${id}-legend`}
      className={cn("@container flex flex-col gap-2", className)}
    >
      <span id={`${id}-legend`} className={hideLegend ? "sr-only" : "text-[13px] font-medium text-fg"}>
        {legend}
      </span>
      <div className={cn("grid gap-3", TILE_COLUMNS[options.length] ?? TILE_FILL)}>
        {options.map((option, i) => (
          <label
            key={option.value}
            data-slot="option-tile"
            className={cn(
              "relative flex min-h-24 cursor-pointer flex-col items-start gap-2 rounded-[20px] border border-border/70 bg-surface-raised p-4 shadow-xs",
              "transition-[transform,box-shadow,border-color,background-color] duration-200 ease-soft",
              "hover:-translate-y-0.5 hover:shadow-md motion-reduce:transition-none motion-reduce:hover:translate-y-0",
              "has-[:checked]:border-accent has-[:checked]:bg-accent-soft has-[:checked]:shadow-md",
              "has-[:focus-visible]:ring-[3px] has-[:focus-visible]:ring-focus/40",
              "has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-55 has-[:disabled]:hover:translate-y-0",
            )}
          >
            <input
              {...inputProps(props, option, multiple)}
              aria-labelledby={`${id}-${i}-label`}
              aria-describedby={option.hint ? `${id}-${i}-hint` : undefined}
              className="peer pointer-events-none absolute inset-0 size-full rounded-[20px] opacity-0"
            />
            <span
              aria-hidden="true"
              className={cn(
                "pointer-events-none absolute right-3 top-3 flex size-5 items-center justify-center border border-border bg-surface text-accent-fg",
                multiple ? "rounded-md" : "rounded-full",
                "peer-checked:border-accent peer-checked:bg-accent [&>svg]:opacity-0 peer-checked:[&>svg]:opacity-100",
              )}
            >
              <Check className="size-3.5" strokeWidth={3} />
            </span>
            {option.icon ? (
              <span aria-hidden="true" className="flex size-11 items-center justify-center [&>img]:size-full">
                {option.icon}
              </span>
            ) : null}
            <span className="flex flex-col gap-0.5 pr-6">
              <span id={`${id}-${i}-label`} className="text-sm font-semibold text-fg">
                {option.label}
              </span>
              {option.hint ? (
                <span id={`${id}-${i}-hint`} className="text-[13px] leading-snug text-fg-muted">
                  {option.hint}
                </span>
              ) : null}
            </span>
          </label>
        ))}
      </div>
    </div>
  );
}

/** A label longer than this does not fit beside another on a phone: the options wrap instead. */
export const SEGMENTED_LONG_LABEL = 16;

/**
 * Whether a Segmented's options flow onto more lines (each label may wrap inside its pill)
 * instead of one sideways-scrolling line: with a hint, with a long label ("All brands,
 * including ones added later"), or when asked (`wrap`). Short options keep one line (r5-08).
 */
export function segmentedWraps(options: readonly ChoiceOption[], wrap?: boolean): boolean {
  return wrap ?? options.some((option) => option.hint || option.label.length > SEGMENTED_LONG_LABEL);
}

/** A pill switcher for a short either/or choice; each option may carry a small picture and a short hint. */
export function Segmented(props: ChoiceProps & { wrap?: boolean }) {
  const { legend, hideLegend, options, className, wrap } = props;
  const id = useId();
  const hinted = segmentedWraps(options, wrap);
  return (
    <div
      role="radiogroup"
      data-slot="segmented"
      aria-labelledby={`${id}-legend`}
      className={cn("flex flex-col items-start gap-2", className)}
    >
      <span id={`${id}-legend`} className={hideLegend ? "sr-only" : "text-[13px] font-medium text-fg"}>
        {legend}
      </span>
      {/* One line: with more options than fit (5 on a 744px iPad), the pill scrolls sideways
          instead of wrapping into a two-row box. */}
      {/* Options with a hint or a long label are too long for one line on a phone: they wrap. */}
      <div
        className={cn(
          "mos-track inline-flex max-w-full items-center gap-1 rounded-[22px] p-1",
          hinted ? "flex-wrap" : "mos-scroll-x",
        )}
      >
        {options.map((option, i) => (
          <label
            key={option.value}
            data-slot="segmented-option"
            className={cn(
              // Whole pills: a label never breaks inside its pill (the track scrolls), unless it carries a hint.
              "relative inline-flex cursor-pointer items-center gap-2 rounded-full px-3.5 text-sm font-medium text-fg-muted",
              hinted ? "min-h-9 py-1.5" : "h-9 shrink-0 whitespace-nowrap",
              "transition-[color,background-color,box-shadow] duration-150 ease-soft hover:text-fg motion-reduce:transition-none",
              "has-[:checked]:bg-surface-raised has-[:checked]:text-fg has-[:checked]:shadow-sm has-[:checked]:[box-shadow:var(--mos-liquid-shine),0_0_0_1px_color-mix(in_oklab,var(--mos-liquid-edge)_50%,transparent),0_2px_8px_rgb(0_0_0/0.12)]",
              "has-[:focus-visible]:ring-[3px] has-[:focus-visible]:ring-focus/40",
              "has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-50",
            )}
          >
            <input
              {...inputProps(props, option, false)}
              aria-labelledby={`${id}-${i}-label`}
              aria-describedby={option.hint ? `${id}-${i}-hint` : undefined}
              className="pointer-events-none absolute inset-0 size-full rounded-full opacity-0"
            />
            {option.icon ? (
              <span aria-hidden="true" className="flex size-6 items-center justify-center [&>img]:size-full">
                {option.icon}
              </span>
            ) : null}
            <span id={`${id}-${i}-label`}>
              {option.label}
            </span>
            {/* A hint rides beside its own option's label, so it never reads as the other one's. */}
            {option.hint ? (
              <span id={`${id}-${i}-hint`} className="text-[12px] font-normal text-fg-muted">
                {option.hint}
              </span>
            ) : null}
          </label>
        ))}
      </div>
    </div>
  );
}

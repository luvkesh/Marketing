/** How full a budget's window is: a thin bar beside the amounts in words (the numbers are
 * always written out, so the bar never carries meaning alone). */
export function UsedMeter({ label, percent }: { label: string; percent: number }) {
  const full = percent >= 100;
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      aria-valuetext={`${percent}%`}
      className="h-1.5 w-full max-w-md overflow-hidden rounded-full bg-surface-muted"
    >
      <div className={`h-full rounded-full ${full ? "bg-danger" : "bg-accent"}`} style={{ width: `${percent}%` }} />
    </div>
  );
}

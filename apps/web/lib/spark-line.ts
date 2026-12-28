/**
 * A small trend line (the library's mos-spark) worked out from real points: the SVG paths in
 * a 100 × 40 box. A missing point breaks the line, so a day without a number never reads as
 * zero; the area under the line is drawn for each unbroken run.
 */
export interface SparkPaths {
  /** The line, one "M … L …" run per stretch of days with numbers. */
  line: string;
  /** The area under each run, closed at the bottom. */
  fill: string;
  /** The last point with a number, to mark it. */
  last: { x: number; y: number } | null;
  /** How many points had a number. */
  known: number;
}

const W = 100;
const H = 40;
const PAD = 3;

export function sparkPaths(values: readonly (number | null)[]): SparkPaths {
  const known = values.filter((v): v is number => v !== null);
  if (known.length === 0) return { line: "", fill: "", last: null, known: 0 };
  const top = Math.max(...known);
  const bottom = Math.min(0, ...known);
  const span = top - bottom || 1;
  const x = (i: number) =>
    values.length === 1 ? W / 2 : (i / (values.length - 1)) * W;
  const y = (v: number) => H - PAD - ((v - bottom) / span) * (H - PAD * 2);
  const runs: number[][] = [];
  let run: number[] = [];
  values.forEach((v, i) => {
    if (v === null) {
      if (run.length) runs.push(run);
      run = [];
    } else run.push(i);
  });
  if (run.length) runs.push(run);
  const f = (n: number) => n.toFixed(2);
  const line = runs
    .map((r) =>
      r
        .map((i, k) => `${k ? "L" : "M"}${f(x(i))} ${f(y(values[i]!))}`)
        .join(" "),
    )
    .join(" ");
  const fill = runs
    .filter((r) => r.length > 1)
    .map(
      (r) =>
        `${r.map((i, k) => `${k ? "L" : "M"}${f(x(i))} ${f(y(values[i]!))}`).join(" ")} L${f(x(r.at(-1)!))} ${H} L${f(x(r[0]!))} ${H} Z`,
    )
    .join(" ");
  const lastIndex = values.findLastIndex((v) => v !== null);
  return {
    line,
    fill,
    last: { x: x(lastIndex), y: y(values[lastIndex]!) },
    known: known.length,
  };
}

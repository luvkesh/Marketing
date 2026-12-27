import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it, vi } from "vitest";

import { formIdentity } from "@/lib/form-resume";
import { twinFinder, unsavedGuard } from "@/lib/form-twins";

const web = fileURLToPath(new URL("..", import.meta.url));

/** A form as the finder sees it: its button and its hidden fields. */
interface Fake {
  label: string;
  hidden: [string, string][];
}

/** A page of forms, with a counter of identities worked out and a queue of "after this task". */
function page(forms: Fake[]) {
  let computed = 0;
  let pending: (() => void)[] = [];
  const finder = twinFinder<Fake>(
    () => forms,
    (f) => {
      computed += 1;
      return formIdentity(f.label, f.hidden);
    },
    (run) => pending.push(run),
  );
  /** What each ActionForm does as it shows: keep its own identity, then count its twins. */
  const mount = (f: Fake) => {
    finder.remember(f, formIdentity(f.label, f.hidden));
    return finder.twinCount(f);
  };
  const endTask = () => {
    const runs = pending;
    pending = [];
    for (const run of runs) run();
  };
  return { finder, mount, endTask, computed: () => computed };
}

const many = (n: number): Fake[] => Array.from({ length: n }, (_, i) => ({ label: "Reply|", hidden: [["comment_id", `c-${i}`]] }));

describe("forms that look the same (t4 slow phones)", () => {
  it("finds no twin among forms told apart by their hidden fields", () => {
    const forms = many(5);
    const p = page(forms);
    expect(forms.map(p.mount)).toEqual([0, 0, 0, 0, 0]);
  });

  it("finds the twin on both sides, the one that showed first included", () => {
    // Two "Lift this pause" buttons with nothing hidden: neither may save again by itself.
    const a: Fake = { label: "Lift this pause|", hidden: [] };
    const b: Fake = { label: "Lift this pause|", hidden: [] };
    const c: Fake = { label: "Lift this pause|other", hidden: [] };
    const p = page([a, b, c]);
    expect([a, b, c].map(p.mount)).toEqual([1, 1, 0]);
    // Later, at a press: still told.
    p.endTask();
    expect(p.finder.twinCount(a)).toBe(1);
    expect(p.finder.twinCount(c)).toBe(0);
  });

  it("tells forms apart by the fields as the server rendered them, not as a picker changed them", () => {
    const a: Fake = { label: "Save|", hidden: [["places", ""]] };
    const b: Fake = { label: "Save|", hidden: [["places", "IN-AR"]] };
    const p = page([a, b]);
    expect([a, b].map(p.mount)).toEqual([0, 0]);
    p.endTask();
    // A picker fills in a's field later: it is still the form the server rendered.
    a.hidden = [["places", "IN-AR"]];
    expect(p.finder.twinCount(a)).toBe(0);
    expect(p.finder.twinCount(b)).toBe(0);
  });

  it("counts again after the task, so a form that shows later is seen", () => {
    const a: Fake = { label: "Save|", hidden: [] };
    const forms = [a];
    const p = page(forms);
    expect(p.mount(a)).toBe(0);
    p.endTask();
    const b: Fake = { label: "Save|", hidden: [] };
    forms.push(b);
    expect(p.mount(b)).toBe(1);
    expect(p.finder.twinCount(a)).toBe(1);
  });

  it("works out each form's identity once: N forms showing together cost O(N), not N²", () => {
    for (const n of [100, 600]) {
      const forms = many(n);
      const p = page(forms);
      let twins = 0;
      for (const f of forms) twins += p.mount(f);
      expect(twins).toBe(0);
      // The census works out each form not yet shown once; nothing is worked out again.
      expect(p.computed()).toBeLessThanOrEqual(n);
      // A press later on any form reads what is kept.
      p.endTask();
      p.finder.twinCount(forms[0]!);
      expect(p.computed()).toBeLessThanOrEqual(n);
    }
  });

  it("is fast for 600 forms (the old scan took 2.5 s at 4x on a phone)", () => {
    const forms = many(600);
    const p = page(forms);
    const t0 = performance.now();
    for (const f of forms) p.mount(f);
    expect(performance.now() - t0).toBeLessThan(200);
  });
});

describe("one leave-the-page question for all forms", () => {
  function fakeTarget() {
    const listeners = new Set<(e: BeforeUnloadEvent) => void>();
    return {
      listeners,
      addEventListener: vi.fn((_: string, l: (e: BeforeUnloadEvent) => void) => listeners.add(l)),
      removeEventListener: vi.fn((_: string, l: (e: BeforeUnloadEvent) => void) => listeners.delete(l)),
    };
  }
  const leave = (t: ReturnType<typeof fakeTarget>) => {
    const event = { preventDefault: vi.fn(), returnValue: undefined as unknown };
    for (const l of t.listeners) l(event as unknown as BeforeUnloadEvent);
    return event;
  };

  it("adds one listener however many forms, and takes it away with the last", () => {
    const t = fakeTarget();
    const guard = unsavedGuard(t as unknown as Window);
    const offs = Array.from({ length: 600 }, () => guard(() => false));
    expect(t.addEventListener).toHaveBeenCalledTimes(1);
    expect(t.listeners.size).toBe(1);
    for (const off of offs) off();
    expect(t.removeEventListener).toHaveBeenCalledTimes(1);
    expect(t.listeners.size).toBe(0);
  });

  it("asks only when some form holds unsaved words", () => {
    const t = fakeTarget();
    const guard = unsavedGuard(t as unknown as Window);
    let dirty = false;
    guard(() => false);
    const off = guard(() => dirty);
    expect(leave(t).preventDefault).not.toHaveBeenCalled();
    dirty = true;
    const asked = leave(t);
    expect(asked.preventDefault).toHaveBeenCalledTimes(1);
    expect(asked.returnValue).toBe("");
    off();
    expect(leave(t).preventDefault).not.toHaveBeenCalled();
  });

  it("ActionForm uses the shared finder and guard, not a scan or a listener of its own", () => {
    const source = readFileSync(`${web}/components/action-form.tsx`, "utf8");
    expect(source).toContain("twins().remember(form");
    expect(source).toContain("guardUnsaved()(");
    expect(source).not.toContain('addEventListener("beforeunload"');
    expect(source).not.toContain("function twinsOf");
  });
});

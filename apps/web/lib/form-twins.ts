/**
 * Which forms on a page look the same (same button, same hidden fields as the server rendered
 * them), so a form kept across a sign-in, a confirm or an update goes back only to the one form
 * it came from, never to a look-alike (`components/action-form.tsx`).
 *
 * Linear in the number of forms (slow-phone hunt t4, 2026-12-27): every ActionForm used to scan
 * every other form and work out its identity again when it showed, N²/2 identities for N forms,
 * a 2.5 s freeze on a community page with 600 forms on a 4x slower phone. Now each form's
 * identity is worked out once and kept with the form, and the count of forms per identity is
 * made once for all the forms that show together (one pass of effects), not once per form.
 */
export interface TwinFinder<F extends object> {
  /** The form's identity: the one kept for it, else worked out now and kept. */
  identityOf(form: F): string;
  /** Keeps the identity a form worked out for itself as it showed (its fields as the server rendered them). */
  remember(form: F, identity: string): void;
  /** How many other forms on the page have the same identity as `form`. */
  twinCount(form: F): number;
}

export function twinFinder<F extends object>(
  /** Every form on the page, as it is now. */
  allForms: () => Iterable<F>,
  /** A form's identity from its fields as they are now, for one not seen before. */
  compute: (form: F) => string,
  /** Runs once the current task is over (the census is good only while the page cannot change). */
  later: (run: () => void) => void = queueMicrotask,
): TwinFinder<F> {
  const known = new WeakMap<F, string>();
  let census: { count: Map<string, number>; forms: Set<F> } | null = null;
  const identityOf = (form: F): string => {
    let identity = known.get(form);
    if (identity === undefined) {
      identity = compute(form);
      known.set(form, identity);
    }
    return identity;
  };
  return {
    identityOf,
    remember(form, identity) {
      const before = known.get(form);
      known.set(form, identity);
      // Counted already under another identity: move it, so the census stays right.
      if (census && census.forms.has(form) && before !== undefined && before !== identity) {
        census.count.set(before, (census.count.get(before) ?? 1) - 1);
        census.count.set(identity, (census.count.get(identity) ?? 0) + 1);
      }
    },
    twinCount(form) {
      if (!census) {
        const count = new Map<string, number>();
        const forms = new Set<F>();
        for (const f of allForms()) {
          forms.add(f);
          const identity = identityOf(f);
          count.set(identity, (count.get(identity) ?? 0) + 1);
        }
        census = { count, forms };
        // React runs the effects of every form that shows in one go, without the page changing
        // in between: they share this census. Anything later (more forms, a press) counts again.
        later(() => {
          census = null;
        });
      }
      const same = census.count.get(identityOf(form)) ?? 0;
      return census.forms.has(form) ? same - 1 : same;
    },
  };
}

/**
 * One `beforeunload` listener for every form on the page (not one each): leaving the page asks
 * first when any form says it holds typed words not yet saved.
 */
export function unsavedGuard(target: Pick<Window, "addEventListener" | "removeEventListener">) {
  const checks = new Set<() => boolean>();
  const warn = (event: BeforeUnloadEvent) => {
    for (const unsaved of checks) {
      if (!unsaved()) continue;
      event.preventDefault();
      // Older browsers need a value; they show their own words, not this.
      event.returnValue = "";
      return;
    }
  };
  /** Adds a form's check; the function returned takes it away. */
  return (unsaved: () => boolean): (() => void) => {
    if (checks.size === 0) target.addEventListener("beforeunload", warn);
    checks.add(unsaved);
    return () => {
      checks.delete(unsaved);
      if (checks.size === 0) target.removeEventListener("beforeunload", warn);
    };
  };
}

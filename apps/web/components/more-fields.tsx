import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";

/**
 * Progressive disclosure for the less used fields of a form: they wait behind one click and
 * keep their defaults. Unlike the kit's `Disclosure`, which takes its content out of the
 * page while closed, this is a native <details>, so the fields stay in the form and are
 * sent with it whether or not the person opened them. Looks and moves like `Disclosure`
 * (chevron turns, content fades in over 200 ms; reduced motion turns that off).
 */
export function MoreFields({
  label = "More choices",
  className,
  children,
}: {
  label?: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <details className={`group ${className ?? ""}`} data-slot="more-fields">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 rounded-sm text-sm font-medium text-accent transition-colors duration-150 hover:text-accent-strong [&::-webkit-details-marker]:hidden">
        <ChevronRight
          aria-hidden="true"
          className="size-4 transition-transform duration-200 ease-soft group-open:rotate-90"
        />
        {label}
      </summary>
      <div className="flex flex-col gap-3 pt-3 group-open:animate-in group-open:fade-in-0 group-open:duration-200">
        {children}
      </div>
    </details>
  );
}

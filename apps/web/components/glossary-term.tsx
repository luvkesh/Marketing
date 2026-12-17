import { Term } from "@mos/ui";
import type { ReactNode } from "react";

import { glossaryEntry } from "@/lib/glossary";

/**
 * A term from the glossary in plain words, with the platform's own name and a one-line
 * explanation on hover, focus or tap. Text without an entry is shown as it is.
 */
export function GlossaryTerm({ id, children }: { id: string; children?: ReactNode }) {
  const entry = glossaryEntry(id);
  if (!entry) return <>{children}</>;
  return (
    <Term term={entry.term} explanation={entry.explanation}>
      {children ?? entry.plain}
    </Term>
  );
}

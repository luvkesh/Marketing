"use client";

import { Field, Input } from "@mos/ui";
import { useState } from "react";

import { CSV_MAX_BYTES, csvTooBig, megabytes } from "@/lib/csv-file";

/**
 * A CSV file field for an import. A file too big is said beside the field as soon as it is
 * chosen, and the form will not send it: sent, it would be refused before the import runs.
 */
export function CsvFileField({ id, label, required, className }: { id: string; label: string; required?: boolean; className?: string }) {
  const [error, setError] = useState<string | undefined>(undefined);
  return (
    <Field id={id} label={label} hint={`Up to ${megabytes(CSV_MAX_BYTES)}.`} error={error}>
      <Input
        id={id}
        name="file"
        type="file"
        accept=".csv,text/csv"
        required={required}
        className={className}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        onChange={(e) => {
          const input = e.currentTarget;
          const file = input.files?.[0];
          const problem = file ? csvTooBig(file.size) : null;
          // The browser holds the form back while the field says why.
          input.setCustomValidity(problem ?? "");
          setError(problem ?? undefined);
        }}
      />
    </Field>
  );
}

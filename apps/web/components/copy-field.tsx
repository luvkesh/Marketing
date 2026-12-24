"use client";

import { Button, Field, Input, Textarea } from "@mos/ui";
import { useId, useState } from "react";

/** A read-only value to copy, such as a link shown only once, or a post's text
 * (``multiline``). */
export function CopyField({
  label,
  value,
  hint,
  multiline = false,
}: {
  label: string;
  value: string;
  hint?: string;
  multiline?: boolean;
}) {
  const id = useId();
  const [copied, setCopied] = useState(false);
  return (
    <Field id={id} label={label} hint={hint}>
      {/* The Copy button goes under the box when the row has no room for both (a 320px phone),
          so the text keeps the full width instead of one word per line. */}
      <div className="flex flex-wrap items-start gap-2 [&>:first-child]:min-w-0 [&>:first-child]:flex-[1_1_14rem]">
        {multiline ? (
          <Textarea
            id={id}
            readOnly
            value={value}
            rows={Math.min(8, value.split("\n").length + 1)}
            onFocus={(e) => e.currentTarget.select()}
          />
        ) : (
          <Input id={id} readOnly value={value} onFocus={(e) => e.currentTarget.select()} />
        )}
        <Button
          type="button"
          variant="secondary"
          onClick={() => {
            void navigator.clipboard
              .writeText(value)
              .then(() => setCopied(true))
              .catch(() => setCopied(false));
          }}
        >
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
    </Field>
  );
}

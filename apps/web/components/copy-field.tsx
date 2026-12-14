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
      <div className="flex gap-2">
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

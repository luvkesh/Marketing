import { isProblem } from "@mos/api-client";
import { InlineAlert } from "@mos/ui";

import { CopyField } from "@/components/copy-field";
import { ADMIN_MESSAGES } from "@/lib/tenants";

/** Why the admin API refused a page, in words an operator can act on. */
export function AdminRefused({ error, inline = false }: { error: unknown; inline?: boolean }) {
  const code = isProblem(error) ? error.code : "";
  const detail: unknown = isProblem(error) ? (error as { detail?: unknown }).detail : undefined;
  const subject =
    detail && typeof detail === "object" && "subject" in detail && typeof detail.subject === "string"
      ? detail.subject
      : null;
  // Inside a page (a view of one business) it is a part of that page's <main>, not a second one.
  const Wrapper = inline ? "div" : "main";
  return (
    <Wrapper className={inline ? "max-w-lg" : "mx-auto mt-16 max-w-lg px-4"}>
      <InlineAlert tone="danger" title={ADMIN_MESSAGES[code] ?? "The admin API did not answer. Try again."}>
        {code === "not_platform_admin" ? (
          <div className="flex flex-col gap-3">
            <p>
              Organization roles do not count here. To let this account in, add its account ID to the admin list
              (PLATFORM_ADMIN_SUBJECTS), then sign in again.
            </p>
            {subject ? <CopyField label="Your account ID" value={subject} /> : null}
          </div>
        ) : null}
      </InlineAlert>
    </Wrapper>
  );
}

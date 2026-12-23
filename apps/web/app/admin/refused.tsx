import { isProblem } from "@mos/api-client";
import { Button, InlineAlert } from "@mos/ui";
import Link from "next/link";

import { CopyField } from "@/components/copy-field";
import { ADMIN_MESSAGES, NOT_ADMIN_TEXT } from "@/lib/tenants";

/**
 * Why the admin API refused a page. A customer who lands here is told plainly that this area is for the
 * AutoGrow X team and is sent back to their own business; the account ID stays, for a support request.
 */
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
            <p>{NOT_ADMIN_TEXT}</p>
            <div>
              <Button asChild>
                <Link href="/o">Back to your business</Link>
              </Button>
            </div>
            {subject ? <CopyField label="Your account ID, if support asks for it" value={subject} /> : null}
          </div>
        ) : null}
      </InlineAlert>
    </Wrapper>
  );
}

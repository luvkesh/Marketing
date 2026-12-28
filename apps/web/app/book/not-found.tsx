import { Card, InlineAlert } from "@mos/ui";
import type { Metadata } from "next";

export const metadata: Metadata = { title: { absolute: "This link does not work" }, robots: { index: false, follow: false } };

/**
 * A booking link we do not know, or a business that takes no calls now (or one cut short in a message):
 * the same card as the booking page, with a real 404 status so link checkers report it.
 */
export default function BookNotFound() {
  return (
    <main className="mx-auto max-w-md px-4 py-12">
      <Card className="flex flex-col gap-4">
        <h1 className="text-lg font-semibold">This link does not work</h1>
        <InlineAlert tone="danger" title="We could not find this link">
          It may have been copied only in part, or the business may not take calls right now. Check the link or ask the business for a
          new one.
        </InlineAlert>
      </Card>
    </main>
  );
}

import { Card, Field, InlineAlert, Input, Select, Textarea } from "@mos/ui";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ActionForm } from "@/components/action-form";
import { readBookPage } from "@/lib/book-page";
import { byDay, clockLabel, dayLabel } from "@/lib/booking";

import { bookCall } from "./actions";

export const dynamic = "force-dynamic";

export async function generateMetadata({ params }: { params: Promise<{ token: string }> }): Promise<Metadata> {
  const { token } = await params;
  const found = await readBookPage(token);
  const title = found ? `Book a call with ${found.brand}` : "Book a call";
  return {
    title: { absolute: title },
    description: found ? `Pick a time for ${found.title.toLowerCase()}.` : "This booking link does not work.",
    robots: { index: false, follow: false },
    referrer: "no-referrer",
    openGraph: { type: "website", title, images: [] },
    twitter: { card: "summary", title, images: [] },
  };
}

/**
 * A lead's booking page (Lead Hunter part 3). The person who opens it has no account here.
 * They pick one of the business's free times and leave a way to reach them; the business
 * sees the call on its Lead Hunter page. Picking again moves the call.
 */
export default async function BookPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const found = await readBookPage(token);
  if (!found) notFound();
  const zone = found.time_zone;
  const days = byDay(found.free, zone);
  return (
    <main className="mx-auto max-w-md px-4 py-12">
      <Card className="flex flex-col gap-4">
        <h1 className="text-lg font-semibold">{found.title}</h1>
        <p className="text-sm text-fg-muted">
          {found.brand} · {found.call_minutes} minutes · {found.where}
        </p>
        {found.booked ? (
          <div data-testid="booked-call">
            <InlineAlert tone="success" title="Your call is booked">
              {dayLabel(found.booked.starts_at, zone)} at {clockLabel(found.booked.starts_at, zone)} ({zone}). To move it, pick
              another time below.
            </InlineAlert>
          </div>
        ) : (
          <p className="text-sm">Hello {found.name}, pick a time that suits you.</p>
        )}
        {days.length === 0 ? (
          <InlineAlert tone="warning" title="No free times right now">
            Every time is taken for now. Message {found.brand} and they will find one with you.
          </InlineAlert>
        ) : (
          <ActionForm
            action={bookCall.bind(null, token)}
            submitLabel={found.booked ? "Move my call" : "Book my call"}
            pendingLabel="Booking…"
            className="flex flex-col gap-3"
          >
            <Field id="starts_at" label="Time" hint={`Times are in ${zone}.`}>
              <Select id="starts_at" name="starts_at" required defaultValue="">
                <option value="" disabled>
                  Pick a time
                </option>
                {days.map((d) => (
                  <optgroup key={d.day} label={d.day}>
                    {d.times.map((iso) => (
                      <option key={iso} value={iso}>
                        {d.day}, {clockLabel(iso, zone)}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </Select>
            </Field>
            <Field id="name" label="Your name">
              <Input id="name" name="name" required maxLength={200} defaultValue={found.name} autoComplete="name" />
            </Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field id="phone" label="Phone">
                <Input id="phone" name="phone" type="tel" maxLength={20} autoComplete="tel" />
              </Field>
              <Field id="email" label="Email">
                <Input id="email" name="email" type="email" maxLength={254} autoComplete="email" />
              </Field>
            </div>
            <Field id="note" label="Anything they should know?" hint="Optional.">
              <Textarea id="note" name="note" rows={2} maxLength={500} />
            </Field>
            <p className="text-[0.8125rem] text-fg-muted">
              Leave a phone number or an email. Only {found.brand} sees them, to reach you for this call.
            </p>
          </ActionForm>
        )}
      </Card>
    </main>
  );
}

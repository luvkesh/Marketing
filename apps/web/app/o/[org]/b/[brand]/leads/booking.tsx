import { Badge, Card, Disclosure, Field, Input, Select } from "@mos/ui";

import type { components } from "@mos/api-client";

import { ActionForm } from "@/components/action-form";
import { CALL_MINUTES, GAP_MINUTES, WEEKDAYS } from "@/lib/booking";

import { saveBookingTimes } from "./hunter-actions";

export type BookingTimes = components["schemas"]["BookingTimesOut"];

/**
 * Lead Hunter part 3: when the business takes calls. Each lead then has a booking link to
 * send in a reply; the lead picks one of the free times on their own page.
 */
export function BookingHours({ org, brand, times, canManage }: { org: string; brand: string; times: BookingTimes; canManage: boolean }) {
  const open = Object.entries(times.hours).filter(([, spans]) => spans.length > 0).length;
  return (
    <section aria-labelledby="call-booking" className="mt-8 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="call-booking" className="text-lg font-semibold">
          Call booking
        </h2>
        <span data-testid="booking-state">
          <Badge tone={times.taking ? "success" : "neutral"}>{times.taking ? "Taking calls" : "Off"}</Badge>
        </span>
      </div>
      <p className="max-w-2xl text-[0.8125rem] text-fg-muted">
        {times.taking
          ? `Leads can book a ${times.call_minutes}-minute call on ${open} ${open === 1 ? "day" : "days"} a week, up to ${times.days_ahead} days ahead. Copy a lead's booking link and send it in your reply.`
          : "Turn it on to give each lead a booking link. They pick a free time and leave a number, and the call shows here."}
      </p>
      {canManage ? (
        <Card>
          <Disclosure keepMounted label="Set when you take calls" openLabel="Close">
            <ActionForm
              action={saveBookingTimes.bind(null, org, brand)}
              submitLabel="Save call booking"
              resumeKey="booking-hours"
              className="flex flex-col gap-3 pt-2"
            >
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" name="taking" defaultChecked={times.taking} /> Leads can book calls
              </label>
              <div className="grid gap-3 sm:grid-cols-2">
                <Field id="booking-title" label="What the call is called">
                  <Input id="booking-title" name="title" maxLength={120} defaultValue={times.title} required />
                </Field>
                <Field id="booking-where" label="How the call happens" hint="Leads read this before they book.">
                  <Input id="booking-where" name="where" maxLength={300} defaultValue={times.where} required />
                </Field>
              </div>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <Field id="booking-length" label="Call length">
                  <Select id="booking-length" name="call_minutes" defaultValue={String(times.call_minutes)}>
                    {CALL_MINUTES.map((m) => (
                      <option key={m} value={m}>
                        {m} minutes
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="booking-gap" label="Break after each call">
                  <Select id="booking-gap" name="gap_minutes" defaultValue={String(times.gap_minutes)}>
                    {GAP_MINUTES.map((m) => (
                      <option key={m} value={m}>
                        {m === 0 ? "None" : `${m} minutes`}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field id="booking-ahead" label="Days ahead">
                  <Input id="booking-ahead" name="days_ahead" type="number" min={1} max={30} defaultValue={times.days_ahead} />
                </Field>
                <Field id="booking-notice" label="Hours' notice">
                  <Input id="booking-notice" name="notice_hours" type="number" min={0} max={72} defaultValue={times.notice_hours} />
                </Field>
              </div>
              <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 text-sm font-medium">Hours ({times.time_zone}). Leave a day empty when you take no calls.</legend>
                {WEEKDAYS.map(({ key, label }) => {
                  const span = times.hours[key]?.[0];
                  return (
                    <div key={key} className="grid grid-cols-[7rem_1fr_1fr] items-center gap-2 text-sm">
                      <span>{label}</span>
                      <Input aria-label={`${label} from`} name={`from_${key}`} type="time" step={300} defaultValue={span?.[0] ?? ""} />
                      <Input aria-label={`${label} to`} name={`to_${key}`} type="time" step={300} defaultValue={span?.[1] ?? ""} />
                    </div>
                  );
                })}
              </fieldset>
            </ActionForm>
          </Disclosure>
        </Card>
      ) : null}
    </section>
  );
}

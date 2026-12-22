import { Input } from "@mos/ui";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Safari draws an empty date-and-time field with today at 12:30 PM (w1 #3): the library
// marks an empty one so its CSS (mos-date[data-empty]) can hide that text.
describe("date and time fields", () => {
  it("marks an empty date or time field, and only that", () => {
    const empty = renderToStaticMarkup(<Input id="when" name="when" type="datetime-local" />);
    expect(empty).toContain("mos-date");
    expect(empty).toContain('data-empty=""');
    const filled = renderToStaticMarkup(<Input id="when" type="datetime-local" defaultValue="2027-01-05T10:00" />);
    expect(filled).toContain("mos-date");
    expect(filled).not.toContain("data-empty");
    const controlled = renderToStaticMarkup(<Input id="day" type="date" value="" readOnly />);
    expect(controlled).toContain('data-empty=""');
    const text = renderToStaticMarkup(<Input id="name" />);
    expect(text).not.toContain("mos-date");
    expect(text).not.toContain("data-empty");
  });
});

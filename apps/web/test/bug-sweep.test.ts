import { describe, expect, it } from "vitest";

import { auditActionLabel } from "@/lib/audit-log";
import { problemState } from "@/lib/form";
import { parseFactValue } from "@/lib/knowledge";
import { toMinor } from "@/lib/money";

const problem = (code: string, title: string, detail?: unknown) => ({ type: "about:blank", status: 422, code, title, detail });

describe("form errors give the reason in plain words", () => {
  it("keeps a service's own reason, from the detail or the title", () => {
    expect(problemState(problem("validation_failed", "x", "'r/x y' is not a valid subreddit")).details).toEqual([
      "'r/x y' is not a valid subreddit.",
    ]);
    expect(problemState(problem("validation_failed", "a slug is lower-case letters and digits joined by -")).details).toEqual([
      "A slug is lower-case letters and digits joined by -.",
    ]);
    // The schema's own title carries no reason: nothing is made up.
    expect(problemState(problem("validation_failed", "request validation failed")).details).toBeUndefined();
  });

  it("names the field and says what is wrong instead of the schema's message", () => {
    const details = problemState(
      problem("validation_failed", "request validation failed", [
        { loc: ["body", "name"], msg: "String should have at least 1 character" },
        { loc: ["body", "tags", 0], msg: "String should have at most 40 characters" },
        { loc: ["body", "baseline_value"], msg: "Input should be a valid decimal" },
        { loc: ["body", "limit_minor"], msg: "Input should be less than or equal to 1000000000000000" },
        { loc: ["body", "destination_url"], msg: "String should match pattern '^https://\\S+$'" },
        { loc: ["body"], msg: "Value error, timeframe_end must be after timeframe_start" },
      ]),
    ).details;
    expect(details).toEqual([
      "Name can't be empty.",
      "Tags can be at most 40 characters long.",
      "Baseline value must be a number.",
      "Limit is too large.",
      "Destination url is not in the right form.",
      "Timeframe end must be after timeframe start.",
    ]);
  });
});

describe("money fields read commas only as grouping", () => {
  it("accepts Indian and Western grouping and refuses typos", () => {
    expect(toMinor("1,00,000", "INR")).toBe(10_000_000);
    expect(toMinor("1,234,567.50", "USD")).toBe(123_456_750);
    expect(toMinor("1,2,3", "INR")).toBeNull();
    expect(toMinor("1,0", "INR")).toBeNull();
  });
});

describe("knowledge fact values", () => {
  it("keeps a number JavaScript cannot hold exactly as the text typed", () => {
    expect(parseFactValue("9876543210123456789")).toBe("9876543210123456789");
    expect(parseFactValue("42")).toBe(42);
    expect(parseFactValue("true")).toBe(true);
    expect(parseFactValue("Goa")).toBe("Goa");
  });
});

describe("activity history in plain words", () => {
  it("turns an action code into a sentence", () => {
    expect(auditActionLabel("data_export.requested")).toBe("Data export requested");
    expect(auditActionLabel("org.suspended")).toBe("Organization suspended");
    expect(auditActionLabel("governance.pause.activated")).toBe("Governance pause activated");
  });
});

import { describe, expect, it } from "vitest";

import { addressNotValid } from "@/lib/api-problems";

const problem = (detail: unknown, code = "validation_failed") => ({
  title: "request validation failed",
  status: 422,
  code,
  detail,
});
const inPath = { loc: ["path", "campaign_id"], msg: "Input should be a valid UUID", type: "uuid_parsing" };
const inQuery = { loc: ["query", "days"], msg: "Input should be a valid integer", type: "int_parsing" };

describe("an address whose id is not an id", () => {
  it("is a page that does not exist when every error names a path parameter", () => {
    expect(addressNotValid(422, problem([inPath]))).toBe(true);
    expect(addressNotValid(422, problem([inPath, { ...inPath, loc: ["path", "brand_id"] }]))).toBe(true);
  });

  it("stays an error for a bad query value, a bad body or another refusal", () => {
    expect(addressNotValid(422, problem([inQuery]))).toBe(false);
    expect(addressNotValid(422, problem([inPath, inQuery]))).toBe(false);
    expect(addressNotValid(422, problem([{ loc: ["body", "name"], msg: "", type: "missing" }]))).toBe(false);
    expect(addressNotValid(422, problem([]))).toBe(false);
    expect(addressNotValid(422, problem("too many points", "too_many_points"))).toBe(false);
    expect(addressNotValid(400, problem([inPath]))).toBe(false);
    expect(addressNotValid(422, undefined)).toBe(false);
  });
});

describe("a refusal with no message of its own", () => {
  it("is shown as a sentence, not as the API's bare title", async () => {
    const { problemState, sentence } = await import("@/lib/form");
    expect(sentence("a learning with this name exists")).toBe("A learning with this name exists.");
    expect(sentence("Already done.")).toBe("Already done.");
    expect(sentence("  ")).toBe("");
    expect(problemState({ status: 409, code: "not_listed_here", title: "a thing like this exists" }).error).toBe(
      "A thing like this exists.",
    );
    expect(problemState({ status: 409, code: "theme_exists", title: "a theme with this name exists" }).error).toBe(
      "You already count a theme with that name.",
    );
  });
});

describe("a refusal that names a field", () => {
  const tooLong = (loc: (string | number)[]) => ({
    title: "request validation failed",
    status: 422,
    code: "validation_failed",
    detail: [{ loc, msg: "String should have at most 40 characters", type: "string_too_long" }],
  });

  it("names the field by the form's own label when the form gives one", async () => {
    const { problemState } = await import("@/lib/form");
    expect(problemState(tooLong(["body", "add", 0]), undefined, { add: "Tag names" }).details).toEqual([
      "Tag names can be at most 40 characters long.",
    ]);
    expect(problemState(tooLong(["body", "terms", 2]), undefined, { terms: "Words or phrases" }).details).toEqual([
      "Words or phrases can be at most 40 characters long.",
    ]);
    // Without a label the API's name is put in plain words, as before.
    expect(problemState(tooLong(["body", "add", 0])).details).toEqual(["Add can be at most 40 characters long."]);
  });

  it("puts a service's reason in plain words, with the form's label for the field", async () => {
    const { plainReason, problemState } = await import("@/lib/form");
    const future = { status: 422, code: "invalid_time", title: "ordered_at is in the future" };
    expect(problemState(future).error).toBe("Ordered at can't be in the future.");
    expect(problemState(future, undefined, { ordered_at: "Paid on" }).error).toBe("Paid on can't be in the future.");
    const zoneless = { status: 422, code: "invalid_time", title: "paid_at needs a time zone (for example 2026-03-01T10:00:00Z)" };
    expect(problemState(zoneless, undefined, { paid_at: "Paid on" }).error).toBe("Paid on needs a time zone.");
    // Only whole field names are replaced.
    expect(plainReason("timeframe_end must be after timeframe_start", { timeframe_end: "End", timeframe_start: "Start" })).toBe(
      "End must be after Start.",
    );
    expect(plainReason("text is too long", { text: "Reply" })).toBe("Reply is too long.");
    expect(plainReason("the text is too long", { text: "Reply" })).toBe("The text is too long.");
    expect(plainReason("constructor is odd", {})).toBe("Constructor is odd.");
  });
});

describe("a reason that names an API field", () => {
  it("uses the form's own label for the field when the form gives one", async () => {
    const { problemState } = await import("@/lib/form");
    const labels = { alpha: "Chance of a false winner", redeem_url: "Link to use the offer" };
    const bad = problem([
      { loc: ["body", "change", "offer", "redeem_url"], msg: "String should match pattern '^https://'", type: "x" },
    ]);
    expect(problemState(bad, undefined, labels).details).toEqual(["Link to use the offer is not in the right form."]);
    // Without labels, it keeps the API's name in words, as before.
    expect(problemState(bad).details).toEqual(["Redeem url is not in the right form."]);
    const own = { status: 422, code: "validation_failed", title: "alpha must be above 0 and below 0.5" };
    expect(problemState(own, undefined, labels).details).toEqual(["Chance of a false winner must be above 0 and below 0.5."]);
    // A one-word name inside the reason stays (it may be an ordinary word: "the text is too long").
    const mid = { status: 422, code: "effect_out_of_range", title: "the alpha is too big" };
    expect(problemState(mid, undefined, labels).error).toBe("The alpha is too big.");
    // A word that only contains a key is left alone.
    expect(problemState({ ...own, title: "alphabet soup" }, undefined, labels).details).toEqual(["Alphabet soup."]);
  });
});

describe("a percentage target out of range", () => {
  it("does not name the number by its registry name, which the picker does not use", async () => {
    const { problemState } = await import("@/lib/form");
    const state = problemState({
      status: 422,
      code: "percent_out_of_range",
      title: "Conversion rate is a percentage: the target must be between 0 and 100",
      detail: { field: "target_value", min: "0", max: "100" },
    });
    expect(state.error).toBe("This number is a percentage, so the target must be between 0 and 100.");
    expect(
      problemState({ status: 422, code: "percent_out_of_range", title: "x", detail: { field: "baseline_value", min: "-100" } }).error,
    ).toBe("This number is a percentage, so the starting point must be between -100 and 100.");
  });
});

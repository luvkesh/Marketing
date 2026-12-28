import { describe, expect, it } from "vitest";

import { NAV } from "@/lib/nav";
import { HI_PAGES } from "@/lib/i18n/nav";
import { detailsShare, emptySlots, quizFromForm, slotsOf, starterSlots } from "@/lib/quizzes";

function form(values: Record<string, string>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(values)) f.set(k, v);
  return f;
}

const TRIP = {
  title: "Which trip suits you?",
  asks_email: "on",
  r1_key: "r1",
  r1_title: "Beach days",
  r1_text: "Goa is calling.",
  r2_key: "r2",
  r2_title: "Hill air",
  r2_text: "Try Manali.",
  r2_link: "trips.example/hills",
  q1_text: "Your perfect day?",
  q1_a1_text: "A hammock",
  q1_a1_to: "r1",
  q1_a2_text: "A summit",
  q1_a2_to: "r2",
};

describe("Quiz Hook form", () => {
  it("is a page in Reach customers, with a Hindi name", () => {
    expect(NAV.find((n) => n.segment === "quizzes")?.group).toBe("reach");
    expect(HI_PAGES.quizzes).toBeTruthy();
  });

  it("turns the filled slots into a quiz, each answer giving its result points", () => {
    const parsed = quizFromForm(form(TRIP));
    expect("body" in parsed).toBe(true);
    if (!("body" in parsed)) return;
    expect(parsed.body.outcomes.map((o) => o.key)).toEqual(["r1", "r2"]);
    expect(parsed.body.outcomes[1]?.link_url).toBe("https://trips.example/hills");
    expect(parsed.body.questions).toHaveLength(1);
    expect(parsed.body.questions[0]?.answers[1]?.points).toEqual({ r2: 2 });
    expect([parsed.body.asks_email, parsed.body.asks_phone]).toEqual([true, false]);
  });

  it("says what to fix in plain words", () => {
    const cases: [Record<string, string>, string][] = [
      [{ ...TRIP, asks_email: "" }, "Ask for an email address"],
      [{ ...TRIP, r2_title: "", r2_text: "", r2_link: "" }, "at least two results"],
      [{ ...TRIP, q1_a2_to: "" }, "Choose which result “A summit” leads to"],
      [{ ...TRIP, q1_a2_to: "r1" }, "No answer leads to “Hill air”"],
      [{ ...TRIP, r2_link: "http:// bad" }, "full web address"],
    ];
    for (const [values, words] of cases) {
      const parsed = quizFromForm(form(values));
      expect("error" in parsed ? parsed.error : "").toContain(words);
    }
  });

  it("shows a saved quiz in the slots, each answer at its strongest result", () => {
    const slots = slotsOf({
      title: "T",
      intro: null,
      asks_email: true,
      asks_phone: false,
      outcomes: [
        { key: "beach", title: "Beach", text: "b", link_url: null, finished: 0 },
        { key: "r2", title: "Hills", text: "h", link_url: null, finished: 0 },
      ],
      questions: [{ key: "q", text: "Q", answers: [{ key: "a", text: "A", points: { beach: 1, r2: 3 } }] }],
    });
    expect(slots.results[0]?.key).toBe("beach");
    // A new slot's key never clashes with a saved one.
    expect(new Set(slots.results.map((r) => r.key)).size).toBe(slots.results.length);
    expect(slots.questions[0]?.answers[0]?.to).toBe("r2");
    expect(emptySlots().results).toHaveLength(6);
  });

  it("gives the share of people who left details only when someone finished", () => {
    expect(detailsShare(0, 0)).toBeNull();
    expect(detailsShare(4, 1)).toBe("25% left their details");
  });
});

describe("the ready quiz", () => {
  it("is a whole quiz: every answer leads to one of its results", () => {
    const slots = starterSlots();
    const results = new Set(slots.results.filter((r) => r.title).map((r) => r.key));
    const asked = slots.questions.filter((q) => q.text);
    expect(results.size).toBe(3);
    expect(asked).toHaveLength(3);
    for (const q of asked) {
      const answers = q.answers.filter((a) => a.text);
      expect(answers.length).toBeGreaterThanOrEqual(2);
      for (const a of answers) expect(results.has(a.to)).toBe(true);
    }
  });
});

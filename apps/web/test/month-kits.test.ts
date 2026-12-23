import { describe, expect, it } from "vitest";

import { ART } from "@/lib/art";
import {
  approvalDoes,
  goalArt,
  goalMonths,
  ideaNote,
  type Kit,
  KIT_STEPS,
  madeAllLine,
  makeAllLabel,
  outcomeLine,
  pace,
  PACES,
} from "@/lib/month-kits";

type Idea = NonNullable<Kit["ideas"]>["ideas"][number];
type Item = NonNullable<Kit["plan"]>["items"][number];

const idea = (more: Partial<Idea>): Idea => ({
  index: 0,
  topic: "Monsoon treks",
  description: "A guide.",
  status: "pending",
  included: true,
  issues: [],
  warnings: [],
  opportunity_id: null,
  ...more,
});
const item = (issues: Item["issues"] = []) => ({ issues }) as Item;
const kit = (ideas: Idea[], items: Item[], strategy: boolean) =>
  ({
    ideas: { ideas },
    plan: { items },
    needs_strategy_approval: strategy,
  }) as unknown as Kit;

describe("plan my month", () => {
  it("says what one approval does, part by part", () => {
    expect(
      approvalDoes(
        kit([idea({}), idea({ included: false })], [item(), item()], true),
      ),
    ).toEqual([
      "Keeps 1 idea",
      "Approves the strategy",
      "Adds 2 posts to your calendar",
    ]);
    const broken = item([{ code: "x", message: "No." }] as Item["issues"]);
    expect(approvalDoes(kit([], [item(), broken], false))).toEqual([
      "Adds 1 post to your calendar",
    ]);
    expect(approvalDoes(kit([], [broken], false))).toEqual([]);
  });

  it("says what the approval did", () => {
    expect(
      outcomeLine({
        entries_created: 12,
        strategy_approved: true,
        ideas_accepted: 2,
      }),
    ).toBe(
      "12 posts are on your calendar, the strategy is approved and 2 ideas kept.",
    );
    expect(
      outcomeLine({
        entries_created: 1,
        strategy_approved: false,
        ideas_accepted: 0,
      }),
    ).toBe("1 post is on your calendar.");
    expect(
      outcomeLine({
        entries_created: 0,
        strategy_approved: false,
        ideas_accepted: 0,
      }),
    ).toBe("Nothing was added.");
  });

  it("explains an idea the approval leaves out", () => {
    expect(ideaNote(idea({}))).toBe("");
    expect(
      ideaNote(idea({ included: false, issues: ["unknown_finding"] })),
    ).toBe("Left out: it breaks a rule");
    expect(
      ideaNote(idea({ included: false, warnings: ["weak_evidence"] })),
    ).toBe("Left out: needs a closer look");
    expect(ideaNote(idea({ included: false, status: "accepted" }))).toBe(
      "Already kept",
    );
  });

  it("takes 1 to 60 posts and falls back to the steady pace", () => {
    expect(pace("")).toBe(12);
    expect(pace("30")).toBe(30);
    expect(pace("0")).toBeNull();
    expect(pace("61")).toBeNull();
    expect(pace("2.5")).toBeNull();
    for (const p of PACES) expect(pace(String(p.value))).toBe(p.value);
  });

  it("has a picture for every step and any goal", () => {
    for (const s of KIT_STEPS) expect(ART).toContain(s.art);
    expect(goalArt("More sales")).toBe("shopping-bag");
    expect(goalArt("Bookings")).toBe("target");
    expect(goalArt(null)).toBe("target");
  });
});

describe("making the month's posts (t1-7) and its months (t1-12)", () => {
  it("counts in words, one post or many", () => {
    expect(makeAllLabel(1)).toBe("Have your AI team make the last post");
    expect(makeAllLabel(7)).toBe("Have your AI team make all 7 posts");
    expect(madeAllLine(7, 1)).toBe(
      "Your AI team drafted 7 briefs and sent them for approval. 1 post already had a brief and was left as it is. Approve each one and it writes the post.",
    );
    expect(madeAllLine(1, 0)).toBe("Your AI team drafted 1 brief and sent it for approval. Approve each one and it writes the post.");
    expect(madeAllLine(0, 2)).toBe("Nothing new was drafted. 2 posts already had a brief and were left as they are.");
  });
  it("offers only the months the goal runs in", () => {
    const months = ["2026-12", "2027-01", "2027-06", "2027-07", "2028-12"].map((value) => ({ value, label: value }));
    expect(goalMonths(months, "2026-12-22", "2027-06-30").map((m) => m.value)).toEqual(["2026-12", "2027-01", "2027-06"]);
  });
});

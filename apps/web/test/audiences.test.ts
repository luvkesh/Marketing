import { describe, expect, it } from "vitest";

import { fieldLabelOf, sensitiveLine } from "@/lib/audiences";

describe("customer group problems", () => {
  it("names the field as the form does", () => {
    expect(fieldLabelOf("name")).toBe("Name");
    expect(fieldLabelOf("definition.needs[0]")).toBe("Needs");
    expect(fieldLabelOf("definition.pain_points[2]")).toBe("Problems they have");
    expect(fieldLabelOf("definition.odd")).toBe("A field");
  });

  it("says what was sensitive and where, without field paths", () => {
    expect(sensitiveLine({ path: "name", match: "Hindu", category: "religion" })).toBe(
      'Name: "Hindu" is about religion. Leave it out.',
    );
    expect(sensitiveLine({ path: "definition.needs[0]", match: "religion", category: "religion" })).toBe(
      'Needs: "religion" is about religion. Leave it out.',
    );
    expect(sensitiveLine({ path: "definition.blood_group", category: "unknown_attribute" })).toBe(
      "A field: this is not a detail a customer group can have.",
    );
  });
});

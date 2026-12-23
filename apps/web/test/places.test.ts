import { describe, expect, it } from "vitest";

import { audienceLine, audienceProblem, placeName } from "@/lib/ads";
import { INDIA_REGIONS, parsePlace, placeLabel, placesProblem } from "@/lib/places";

describe("places", () => {
  it("reads countries, Indian states and cities", () => {
    expect(parsePlace("in")).toMatchObject({ code: "IN", kind: "country" });
    expect(parsePlace("in-tn")).toMatchObject({ code: "IN-TN", kind: "region", country: "IN" });
    expect(parsePlace(" IN-MH /  Pune ")).toMatchObject({ code: "IN-MH/Pune", kind: "city", region: "IN-MH" });
    expect(parsePlace("IN-KL/തിരുവനന്തപുരം")).toMatchObject({ kind: "city" });
    expect(parsePlace("IN-XX")).toEqual({ error: "“IN-XX” is not an Indian state or union territory." });
    expect(parsePlace("India")).toHaveProperty("error");
    expect(parsePlace("Pune")).toHaveProperty("error");
    // A city left empty is asked for, without the state's code.
    expect(parsePlace("IN-MH/")).toEqual({ error: "Write the city's name, such as Pune." });
    expect(parsePlace("IN-MH/   ")).toEqual({ error: "Write the city's name, such as Pune." });
    expect(parsePlace("IN-MH/P*ne")).toEqual({ error: "“P*ne” is not a city name." });
  });

  it("lists the 36 states and union territories with the 2023 codes", () => {
    expect(Object.keys(INDIA_REGIONS)).toHaveLength(36);
    expect(INDIA_REGIONS["IN-TS"]).toBe("Telangana");
    expect(INDIA_REGIONS["IN-UK"]).toBe("Uttarakhand");
  });

  it("names places in plain words", () => {
    expect(placeLabel("IN-MH/Pune", placeName)).toBe("Pune, Maharashtra");
    expect(placeLabel("IN-TN", placeName)).toBe("Tamil Nadu");
    expect(placeLabel("AE", placeName)).toBe("United Arab Emirates");
    expect(audienceLine({ locations: ["IN-KA/Bengaluru", "IN-TN"], age_min: 18, age_max: 65 })).toBe(
      "In Bengaluru, Karnataka, Tamil Nadu · ages 18 to 65+ · everyone",
    );
  });

  it("refuses a place inside another one", () => {
    expect(placesProblem(["IN", "IN-MH"], placeName)).toBe("Maharashtra is inside India. Keep one of them.");
    expect(placesProblem(["IN-MH", "IN-MH/Pune"], placeName)).toBe("Pune, Maharashtra is inside Maharashtra. Keep one of them.");
    expect(placesProblem(["AE", "IN-MH", "IN-KA/Mysuru"], placeName)).toBeNull();
    expect(placesProblem([], placeName)).toBe("Pick at least one place, such as India.");
    expect(audienceProblem({ locations: ["IN", "IN-GA"], age_min: 18, age_max: 65, genders: [], languages: [] })).toBe(
      "Goa is inside India. Keep one of them.",
    );
  });
});

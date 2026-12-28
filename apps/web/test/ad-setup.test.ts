import { describe, expect, it } from "vitest";

import {
  adGaps,
  defaultObjective,
  destinationLine,
  destinationObjective,
  destinationOf,
  destinationsOffered,
  linkHost,
  madeHere,
  objectiveName,
  objectiveOrder,
  objectivesFor,
  suggestedKpi,
} from "@/lib/ads";

const META = {
  objectives: ["OUTCOME_APP_PROMOTION", "OUTCOME_AWARENESS", "OUTCOME_SALES", "OUTCOME_TRAFFIC"],
  ad_objectives: ["OUTCOME_AWARENESS", "OUTCOME_TRAFFIC"],
  ad_group_objectives: ["OUTCOME_AWARENESS", "OUTCOME_TRAFFIC"],
};
const GOOGLE = { objectives: ["SEARCH", "DISPLAY"], ad_objectives: [], ad_group_objectives: ["SEARCH"] };

describe("ad setup lists", () => {
  it("starts on the first aim that makes an ad here, else the platform's first", () => {
    expect(defaultObjective(META)).toBe("OUTCOME_TRAFFIC");
    expect(defaultObjective({ objectives: ["OUTCOME_AWARENESS", "OUTCOME_SALES"], ad_objectives: ["OUTCOME_AWARENESS"] })).toBe(
      "OUTCOME_AWARENESS",
    );
    expect(defaultObjective(GOOGLE)).toBe("SEARCH");
    expect(defaultObjective({ objectives: [], ad_objectives: [] })).toBe("");
  });

  it("offers aims in a fixed order, unknown ones last", () => {
    expect(objectiveOrder(["OUTCOME_SALES", "OUTCOME_NEW", "OUTCOME_TRAFFIC"])).toEqual(["OUTCOME_TRAFFIC", "OUTCOME_SALES", "OUTCOME_NEW"]);
  });

  it("names aims in plain words and falls back to the platform's term", () => {
    expect(objectiveName("OUTCOME_TRAFFIC")).toBe("Visits to your website");
    expect(objectiveName("SEARCH")).toBe("Show up in Google searches");
    expect(objectiveName("OUTCOME_NEW")).toBe("OUTCOME_NEW");
  });

  it("says what is made here for each aim", () => {
    expect(madeHere(META, "OUTCOME_TRAFFIC")).toMatch(/and its ad from your approved post/);
    expect(madeHere(GOOGLE, "SEARCH")).toMatch(/you write its ads on the platform/);
    expect(madeHere(META, "OUTCOME_SALES")).toMatch(/campaign only/);
  });

  it("suggests a judging number the campaign's own numbers give", () => {
    const kpis = ["cpc", "cpm", "ctr", "impressions"];
    expect(suggestedKpi("OUTCOME_AWARENESS", kpis)).toBe("cpm");
    expect(suggestedKpi("OUTCOME_TRAFFIC", kpis)).toBe("cpc");
    expect(suggestedKpi("OUTCOME_SALES", kpis)).toBe("cpc");
    expect(suggestedKpi("OUTCOME_AWARENESS", ["ctr"])).toBe("ctr");
    expect(suggestedKpi("OUTCOME_AWARENESS", [])).toBe("cpc");
  });
});

describe("ad preview", () => {
  it("shows the host of an https link only", () => {
    expect(linkHost(" https://www.example.com/hills?x=1 ")).toBe("www.example.com");
    expect(linkHost("http://example.com")).toBeNull();
    expect(linkHost("https://localhost")).toBeNull();
    expect(linkHost("example.com")).toBeNull();
    expect(linkHost("")).toBeNull();
  });

  it("lists what keeps the ad from being made", () => {
    expect(adGaps(undefined, "")).toEqual(["Choose the post the ad is made from."]);
    expect(adGaps({ text: " ", images: [] }, "http://x.com")).toEqual([
      "The post has no text for the ad: add it in the Studio.",
      "The post has no picture: an ad here shows one.",
      "Add where the ad links to: an https:// address.",
    ]);
    expect(adGaps({ text: "Hills", images: ["/a"] }, "https://example.com")).toEqual([]);
  });
});

describe("chat and form ads", () => {
  const RULES = {
    ...META,
    objectives: [...META.objectives, "OUTCOME_ENGAGEMENT", "OUTCOME_LEADS"],
    chat_objectives: ["OUTCOME_ENGAGEMENT", "OUTCOME_LEADS", "OUTCOME_SALES", "OUTCOME_TRAFFIC"],
    form_objectives: ["OUTCOME_LEADS"],
  };

  it("offers chat and form ads only where the platform makes them", () => {
    expect(destinationsOffered(RULES)).toEqual(["website", "whatsapp", "lead_form"]);
    expect(destinationsOffered(GOOGLE)).toEqual(["website"]);
    expect(destinationObjective(RULES, "whatsapp")).toBe("OUTCOME_ENGAGEMENT");
    expect(destinationObjective(RULES, "lead_form")).toBe("OUTCOME_LEADS");
    expect(objectivesFor(RULES, "lead_form")).toEqual(["OUTCOME_LEADS"]);
    expect(madeHere(RULES, "OUTCOME_LEADS", "lead_form")).toMatch(/its form ad from your approved post/);
    expect(madeHere(RULES, "OUTCOME_AWARENESS", "whatsapp")).toMatch(/Chat ads are not made for this aim/);
  });

  it("reads a chat ad's greeting and up to three questions", () => {
    const form = new FormData();
    form.set("chat_greeting", " Hi! Ask us about Goa. ");
    for (const q of ["Prices?", "", "Dates?", "Rooms?", "More?"]) form.append("chat_question", q);
    expect(destinationOf(form, "whatsapp")).toEqual({
      destination: "whatsapp",
      chat: { greeting: "Hi! Ask us about Goa.", ice_breakers: ["Prices?", "Dates?", "Rooms?"] },
    });
    expect(destinationOf(new FormData(), "whatsapp")).toEqual({ error: "Write the greeting your WhatsApp chat opens with." });
  });

  it("reads a form ad's form and says what is missing", () => {
    const form = new FormData();
    form.append("form_field", "full_name");
    expect(destinationOf(form, "lead_form")).toEqual({ error: "The form must ask for a phone number or an email address." });
    form.append("form_field", "phone");
    expect("error" in destinationOf(form, "lead_form")).toBe(true);
    form.set("form_privacy_url", "https://example.com/privacy");
    form.set("form_thank_you", "Thanks! We will call you.");
    form.append("form_question", "When do you travel?");
    form.append("form_question", "Phone");
    form.set("form_button", "GET_QUOTE");
    expect(destinationOf(form, "lead_form")).toEqual({
      destination: "lead_form",
      lead_form: {
        fields: ["full_name", "phone"],
        questions: [
          { key: "when_do_you_travel", label: "When do you travel?" },
          { key: "question_2", label: "Phone" },
        ],
        privacy_url: "https://example.com/privacy",
        privacy_text: "Privacy policy",
        thank_you: "Thanks! We will call you.",
        button: "GET_QUOTE",
      },
    });
  });

  it("says where a campaign's ads take people", () => {
    expect(destinationLine({ destination: "whatsapp", destination_detail: { greeting: "Hi!" } })).toBe("A WhatsApp chat, opening with “Hi!”");
    expect(
      destinationLine({ destination: "lead_form", destination_detail: { form: { fields: ["phone"], questions: [{ label: "When?" }] } } }),
    ).toBe("A form in the ad asking for: Phone number, When?");
    expect(destinationLine({ destination: "website", destination_detail: null })).toBe("Your website");
  });
});

import { describe, expect, it } from "vitest";

import { DEFAULT_MODE, MODE_HINT, MODES, copyOf, fieldsOf, formatSummary, mediaRule, oneLine, picturesFor, startingCopy, tagUsage, usage, type Limits } from "@/lib/adaptation";
import { problemState } from "@/lib/form";
import { checkFieldLabel, checkLabel, currentReviews } from "@/lib/studio";

const x: Limits = {
  channel: "x",
  format: "thread",
  texts: [{ field: "posts", max_length: 280, counting: "x_weighted", each: true, max_items: 3, forbidden: "" }],
  unlimited_fields: [],
  max_hashtags: 2,
  max_mentions: null,
  min_media: 0,
  max_media: 4,
  images: { types: ["image/jpeg", "image/png"] },
} as unknown as Limits;

const youtube: Limits = {
  channel: "youtube",
  format: "video",
  texts: [
    { field: "title", max_length: 100, counting: "characters", forbidden: "<>" },
    { field: "tags", max_length: 500, counting: "youtube_tags" },
  ],
  unlimited_fields: ["description"],
  min_media: 1,
  max_media: 1,
  videos: { types: ["video/mp4"] },
} as unknown as Limits;

describe("adaptation editor helpers", () => {
  it("lists limited fields first, then the format's other fields", () => {
    expect(fieldsOf(youtube)).toEqual(["title", "tags", "description"]);
  });

  it("counts each post of a thread, and how many there are", () => {
    expect(usage(x, "posts", "First\n\nSecond")).toEqual({
      label: "longest 6 / 280 weighted characters each, 2 / 3 items",
      over: false,
      forbidden: [],
    });
    expect(usage(x, "posts", "a\nb\nc\nd").over).toBe(true);
    expect(usage(x, "posts", "😀".repeat(141)).over).toBe(true);
  });

  it("counts YouTube tags as a total and finds characters the format refuses", () => {
    expect(usage(youtube, "tags", "goa\nhill station").label).toBe("18 / 500 characters");
    expect(usage(youtube, "title", "Best <b>trip</b>")).toMatchObject({ over: false, forbidden: ["<", ">"] });
    expect(usage(youtube, "description", "anything").label).toBeNull();
  });

  it("counts hashtags over the copy except tags", () => {
    expect(tagUsage(x, { posts: "#a #b\n#c", tags: "#d" })).toEqual([{ label: "3 / 2 hashtags", over: true }]);
  });

  it("sends lists as lists and leaves empty fields out", () => {
    const form: Record<string, string> = { title: "Goa", tags: "goa\n\n beach ", description: "  " };
    expect(copyOf(fieldsOf(youtube), (f) => form[f] ?? "")).toEqual({ title: "Goa", tags: ["goa", "beach"] });
  });

  it("starts from the master content", () => {
    const master = { headline: "Hills", core_message: "Cool", body: "Short flight.\n\nCool air.", cta: "Book" };
    expect(startingCopy(["text", "title", "description", "footer"], master)).toEqual({
      text: "Hills\n\nShort flight.\n\nCool air.\n\nBook",
      title: "Hills",
      description: "Cool",
      footer: "",
    });
    expect(startingCopy(["posts"], master).posts).toBe("Hills\nShort flight.\nCool air.\nBook");
  });

  it("describes the media a format takes", () => {
    expect(mediaRule(x)).toBe("0 to 4 images; images as JPEG or PNG.");
    expect(mediaRule({ ...x, images: { types: ["image/jpeg", "image/gif", "image/png"] } } as Limits)).toBe(
      "0 to 4 images; images as JPEG, GIF or PNG.",
    );
    expect(mediaRule(youtube)).toBe("1 video.");
    expect(mediaRule({ channel: "email", format: "newsletter" } as Limits)).toBe("No pictures.");
  });
});

describe("QA panel helpers", () => {
  it("names checks in words and AI reviews as such", () => {
    expect(checkLabel({ check: "format_limits" })).toBe("Within the format's limits");
    expect(checkLabel({ check: "adaptation_mode" })).toBe("Text stays as close to the main version as chosen");
    expect(checkLabel({ check: "qa.brand_reviewer", verdict: "revise" })).toBe("AI brand review");
    expect(checkLabel({ check: "new_check" })).toBe("new check");
  });

  it("picks the newest checks and AI review, keeping the rest as history", () => {
    const reviews = [
      { id: 3, stage: "draft", created_at: "3" },
      { id: 2, stage: "final", created_at: "2" },
      { id: 1, stage: "draft", created_at: "1" },
    ];
    const { checks, ai, older } = currentReviews(reviews);
    expect([checks?.id, ai?.id, older.map((r) => r.id)]).toEqual([3, 2, [1]]);
  });
});

describe("refusals", () => {
  it("names every limit an adaptation breaks", () => {
    const state = problemState({
      status: 422,
      code: "over_format_limit",
      title: "Unprocessable",
      detail: [
        { field: "text", rule: "Over 2,200 characters (2,301)" },
        { field: "media[0]", rule: "Type image/png not accepted" },
      ],
    });
    expect(state.error).toBe("This breaks the format's limits. Nothing was cut: change the copy or media.");
    expect(state.details).toEqual(["text: Over 2,200 characters (2,301)", "media[0]: Type image/png not accepted"]);
  });
});

describe("checkFieldLabel (bug sweep)", () => {
  it("names the fields a check found something in as the editor does", () => {
    expect(checkFieldLabel("core_message")).toBe("Main message");
    expect(checkFieldLabel("headline")).toBe("Headline");
    expect(checkFieldLabel("asset_version_ids[0]")).toBe("Picture 1");
    expect(checkFieldLabel("claim_ids[2]")).toBe("Statement 3");
    expect(checkFieldLabel("media")).toBe("Pictures");
    expect(checkFieldLabel("text")).toBe("Text");
  });
});

describe("the pictures a post in one placement can take", () => {
  const picture = (type: string | null) => ({ current_version: { detected_type: type } });
  it("leaves out a file type the channel refuses and says so", () => {
    const all = [picture("image/jpeg"), picture("image/png"), picture("image/png")];
    const instagram = picturesFor(all, ["image/jpeg"]);
    expect(instagram.usable).toEqual([all[0]]);
    expect(instagram.leftOut).toBe("2 pictures are left out: this kind of post takes JPEG files only.");
    expect(picturesFor(all.slice(0, 2), ["image/jpeg", "image/gif"]).leftOut).toBe(
      "1 picture is left out: this kind of post takes JPEG or GIF files only.",
    );
  });
  it("keeps every picture when the channel names no types or the type is not known", () => {
    const all = [picture("image/png"), picture(null)];
    expect(picturesFor(all, [])).toEqual({ usable: all, leftOut: null });
    expect(picturesFor(all, undefined)).toEqual({ usable: all, leftOut: null });
    expect(picturesFor([picture(null)], ["image/jpeg"])).toEqual({ usable: [picture(null)], leftOut: null });
  });

  it("explains each way of adapting, and starts from Convert to another form", () => {
    for (const m of MODES) expect(MODE_HINT[m.value]).toBeTruthy();
    expect(new Set(MODES.map((m) => MODE_HINT[m.value])).size).toBe(MODES.length);
    expect(DEFAULT_MODE).toBe("convert");
  });

  it("says which limit a list breaks", () => {
    expect(usage(x, "posts", "a\nb\nc\nd").problem).toBe("too many");
    expect(usage(x, "posts", "😀".repeat(141)).problem).toBe("one is too long");
    expect(usage(x, "posts", "a").problem).toBeUndefined();
  });

  it("does not repeat a WhatsApp header in the text, and keeps short fields on one line", () => {
    const master = { headline: "Hills", core_message: "Cool", body: "Short flight.", cta: "Book" };
    expect(startingCopy(["header", "text"], master)).toEqual({ header: "Hills", text: "Short flight.\n\nBook" });
    expect(oneLine(x, "header")).toBe(true);
    expect(oneLine(x, "posts")).toBe(false);
  });

  it("sums up a format's limits in plain words", () => {
    expect(formatSummary(x)).toEqual([
      "Posts: up to 280 characters each (as X counts them), at most 3.",
      "Pictures: 0 to 4 images; images as JPEG or PNG.",
      "At most 2 hashtags.",
    ]);
  });
});


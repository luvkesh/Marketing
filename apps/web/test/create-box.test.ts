import { describe, expect, it } from "vitest";

import {
  allLinks,
  cleanLink,
  creditsFor,
  earlyFields,
  cutText,
  maxWordsFor,
  MAX_POST_WORDS,
  fileKind,
  inspirationCount,
  type MediaModel,
  modelLine,
  modelsFor,
  parseSent,
  sentValue,
  startPicture,
  titleOf,
  topicOf,
  wellFormed,
  wordsLimitProblem,
} from "@/lib/create-box";

/** True when the text has no lone half of an emoji (what the API refuses). */
const whole = (text: string) => !/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(text);

const model = (over: Partial<MediaModel>): MediaModel => ({
  key: "picture_standard",
  kind: "picture",
  effort: "standard",
  label: "Standard",
  models: ["Nano Banana 2"],
  credits: 20,
  credits_per: "picture",
  quality: "Sharp.",
  speed: "About 10 to 20 seconds",
  takes_pictures: true,
  resolution: null,
  default: false,
  ...over,
});

describe("the creation box", () => {
  it("takes pictures and MP4 videos only", () => {
    expect(fileKind({ name: "a.png", type: "image/png" })).toBe("picture");
    expect(fileKind({ name: "a.JPG", type: "" })).toBe("picture");
    expect(fileKind({ name: "clip.mp4", type: "" })).toBe("video");
    expect(fileKind({ name: "clip.mov", type: "video/quicktime" })).toBeNull();
    expect(fileKind({ name: "x.svg", type: "image/svg+xml" })).toBeNull();
  });

  it("sends each checked file in one field and reads it back", () => {
    const sent = { kind: "picture" as const, type: "image/png", assetId: "a1", versionId: "v1" };
    expect(parseSent(sentValue(sent))).toEqual(sent);
    expect(parseSent("audio|x|a|v")).toBeNull();
    expect(parseSent("picture|image/png|a1")).toBeNull();
  });

  it("keeps only real links, once each, with the ones in the words", () => {
    expect(cleanLink("https://example.com/bag.")).toBe("https://example.com/bag");
    expect(cleanLink("example.com")).toBeNull();
    expect(cleanLink("see https://a.com and https://b.com")).toBeNull();
    expect(allLinks(["https://a.com"], "Like https://a.com and https://b.com/x.")).toEqual(["https://a.com", "https://b.com/x"]);
  });

  it("names the post and the file from the first sentence, without links", () => {
    expect(topicOf("Diwali sale on all bags. Show the red one https://a.com")).toBe("Diwali sale on all bags.");
    expect(topicOf("Hi. A post about our new monsoon menu")).toBe("Hi. A post about our new monsoon menu");
    expect(titleOf("Diwali sale on all bags.", "x")).toBe("Diwali sale on all bags");
    expect(titleOf("", "A picture from the Studio")).toBe("A picture from the Studio");
    const long = titleOf("word ".repeat(40), "x");
    expect(long.length).toBeLessThanOrEqual(81);
    expect(long.endsWith("…")).toBe(true);
  });

  it("never cuts an emoji in half when it names the post", () => {
    // An emoji across character 300 was cut in two and the API refused the post.
    const words = `Book ${"a".repeat(294)}😀 more words after it.`;
    const topic = topicOf(words);
    expect(whole(topic)).toBe(true);
    expect(topic.length).toBeLessThanOrEqual(300);
    const title = titleOf(`${"b".repeat(79)}👍🏽 and more`, "x");
    expect(whole(title)).toBe(true);
    expect(cutText("ab👍🏽cd", 3)).toBe("ab");
    expect(cutText("ab👍🏽cd", 6)).toBe("ab👍🏽");
    expect(cutText("short", 300)).toBe("short");
    expect(wellFormed("a\uD83D b")).toBe("a\uFFFD b");
  });

  it("takes as many words as the API keeps, and names the limit instead of cutting", () => {
    expect(maxWordsFor("post")).toBe(MAX_POST_WORDS);
    expect(maxWordsFor("picture")).toBe(2000);
    expect(maxWordsFor("video")).toBe(2000);
    expect(wordsLimitProblem("post", 3675)).toBe("Keep it to 1,000 characters for a post: take out 2,675.");
  });

  it("starts a video from the first JPEG or PNG, never a WebP or a video", () => {
    const f = (kind: "picture" | "video", type: string, id: string) => ({ kind, type, assetId: id, versionId: id });
    expect(startPicture([f("video", "video/mp4", "1"), f("picture", "image/webp", "2"), f("picture", "image/jpeg", "3")])?.versionId).toBe(
      "3",
    );
    expect(startPicture([f("picture", "image/webp", "2")])).toBeUndefined();
  });

  it("lists the models for what is made, the usual one first", () => {
    const list = [
      model({ key: "picture_fast", credits: 10 }),
      model({ key: "picture_standard", default: true }),
      model({ key: "video_best", kind: "video", credits: 150, credits_per: "5 seconds", default: true }),
    ];
    expect(modelsFor(list, "picture")).toEqual({ list: list.slice(0, 2), first: "picture_standard" });
    expect(modelsFor(list, "video").first).toBe("video_best");
    expect(modelsFor(list, "post")).toEqual({ list: [], first: undefined });
    // One fact to a line: a "·"-joined line wrapped mid-phrase in a narrow tile (t3 BUG 21).
    expect(modelLine(list[2]!)).toBe("Nano Banana 2\n150 credits for each 5 seconds\nAbout 10 to 20 seconds");
    expect(modelLine(model({ credits: 1400, models: [] }))).toBe("1,400 credits a picture\nAbout 10 to 20 seconds");
  });

  it("counts a video's credits for each started 5 seconds, as the API charges them", () => {
    const v = { credits: 150, credits_per: "5 seconds" as const };
    expect(creditsFor(v, 5)).toBe(150);
    expect(creditsFor(v, 9)).toBe(300);
    expect(creditsFor({ credits: 20, credits_per: "picture" }, 9)).toBe(20);
  });

  it("reads a press made before the page was ready as the page's own submit would send it", () => {
    const form = new FormData();
    form.append("$ACTION_REF_1", "");
    form.append("$ACTION_1:0", "{}");
    form.append("make_choice", "picture");
    form.append("model_choice", "picture_fast");
    form.append("words", "Monsoon getaway deals to Goa");
    form.append("link_draft", "https://example.com/goa.");
    form.append("aspect_ratio", "4:5");
    form.append("files", "picture|image/png|a|v");
    const out = earlyFields(form);
    expect(out.get("make")).toBe("picture");
    expect(out.get("model")).toBe("picture_fast");
    expect(out.get("words")).toBe("Monsoon getaway deals to Goa");
    expect(out.get("aspect_ratio")).toBe("4:5");
    expect(out.getAll("links")).toEqual(["https://example.com/goa"]);
    expect(out.getAll("files")).toEqual([]);
    expect([...out.keys()].some((k) => k.startsWith("$ACTION"))).toBe(false);
    // Nothing chosen on screen is a post; a link that is not one is left out.
    const bare = new FormData();
    bare.append("words", "x");
    bare.append("link_draft", "not a link");
    expect(earlyFields(bare).get("make")).toBe("post");
    expect(earlyFields(bare).getAll("links")).toEqual([]);
  });

  it("counts what a post must cover", () => {
    expect(inspirationCount("words", 2, 2)).toBe(5);
    expect(inspirationCount("  ", 1, 0)).toBe(1);
  });
});

import { describe, expect, it } from "vitest";

import { type AdminVideo, fileHref, fileLabel, groupTitle, isFormat, languageRows, madeCount, placeText } from "@/lib/guide-videos";

const file = (language: string, language_name: string, format: "app" | "uhd" | "vertical", bytes: number) => ({
  language,
  language_name,
  format,
  width: 1920,
  height: 1080,
  bytes,
});

const lesson: AdminVideo = {
  id: "academy-director-mindset",
  kind: "academy",
  title: "You are the marketing director now",
  course: "AI marketing director",
  chapter: 1,
  chapter_title: "Direct your AI team",
  lesson: 1,
  built_at: "2026-12-22T11:42:00Z",
  files: [
    file("en", "English", "app", 31_441_256),
    file("en", "English", "uhd", 170_216_719),
    file("hi", "हिन्दी", "app", 30_000_000),
  ],
};
const waiting: AdminVideo = { ...lesson, id: "academy-two", lesson: 2, built_at: null, files: [] };
const explainer: AdminVideo = { ...lesson, id: "onboarding", kind: "explainer", course: null, chapter: null, lesson: null };

describe("the guide videos' files in the back office", () => {
  it("gives each language of a video its own row, with the files made of it", () => {
    const [en, hi] = languageRows(lesson);
    expect(en!.name).toBe("English");
    expect(Object.keys(en!.files)).toEqual(["app", "uhd"]);
    expect(Object.keys(hi!.files)).toEqual(["app"]);
    expect(languageRows(waiting)).toEqual([]);
  });

  it("names a lesson's place as its title card does, and an explainer as one", () => {
    expect(placeText(lesson)).toBe("Chapter 1 · Lesson 1");
    expect(placeText(explainer)).toBe("Explainer");
    expect(groupTitle(lesson)).toBe("AI marketing director");
    expect(groupTitle(explainer)).toBe("Explainer videos");
  });

  it("counts videos, not files", () => {
    const all = [lesson, waiting, explainer];
    expect(madeCount(all, "app")).toBe(2);
    expect(madeCount(all, "vertical")).toBe(0);
  });

  it("says what a link downloads", () => {
    expect(fileHref("a", "en", "uhd")).toBe("/admin/videos/file?video=a&language=en&format=uhd");
    expect(fileLabel(lesson, lesson.files[1]!)).toBe(
      "Download You are the marketing director now, 4K master 16:9, English, 162.3 MB",
    );
    expect(isFormat("square")).toBe(true);
    expect(isFormat("portrait")).toBe(false);
  });
});

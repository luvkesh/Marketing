import { describe, expect, it } from "vitest";

import {
  type Academy,
  clock,
  filterHref,
  lessonOf,
  matches,
  minutes,
  moduleArt,
  moduleBrand,
  pickLanguage,
  readFilter,
  said,
  share,
  toggleTag,
} from "@/lib/academy";
import { NAV } from "@/lib/nav";

const video = (id: string) => ({
  id,
  kind: "academy",
  title: { en: id },
  summary: { en: "" },
  languages: ["en"],
  seconds: { en: 120 },
  built_at: null,
  poster_url: null,
});

const academy: Academy = {
  modules: [
    {
      id: "basics",
      title: "Basics",
      summary: "",
      icon: "compass",
      lessons: [
        {
          id: "a",
          title: "A",
          summary: "",
          try_segment: "objectives",
          level: "beginner",
          tags: ["roas", "budgets", "email"],
          video: video("academy-a"),
          finished_at: null,
        },
        {
          id: "b",
          title: "B",
          summary: "",
          try_segment: "studio",
          level: "expert",
          tags: ["whatsapp", "budgets", "email"],
          video: null,
          finished_at: null,
        },
        {
          id: "c",
          title: "C",
          summary: "",
          try_segment: "calendar",
          level: "beginner",
          tags: ["email", "whatsapp", "roas"],
          video: video("academy-c"),
          finished_at: null,
        },
      ],
    },
  ],
  levels: ["beginner", "intermediate", "expert"],
  tags: [
    { id: "roas", label: "ROAS", aliases: ["return on ad spend"] },
    { id: "budgets", label: "Budgets", aliases: ["spend"] },
    { id: "email", label: "Email", aliases: ["newsletter"] },
    { id: "whatsapp", label: "WhatsApp", aliases: ["व्हाट्सऐप"] },
  ],
  paths: [],
  guides: [],
  finished: 0,
  total: 3,
  videos_unavailable: null,
};

describe("Academy", () => {
  it("sits at the top of the menu", () => {
    expect(NAV.find((i) => i.segment === "academy")).toMatchObject({
      label: "Academy",
      icon: "academy",
    });
  });

  it("writes lengths the way a player does", () => {
    expect(clock(0)).toBe("0:00");
    expect(clock(245.4)).toBe("4:05");
    expect(clock(3723)).toBe("1:02:03");
    expect(minutes(140)).toBe("2 min");
    expect(minutes(10)).toBe("1 min");
    expect(minutes(undefined)).toBeNull();
  });

  it("plays the language asked for, else the app's, else English, and only one the video has", () => {
    expect(pickLanguage(["en", "hi"], "hi", "en-IN")).toBe("hi");
    expect(pickLanguage(["en", "hi"], undefined, "hi-IN")).toBe("hi");
    expect(pickLanguage(["en", "hi"], "fr", "en-IN")).toBe("en");
    expect(pickLanguage(["hi"], undefined, "en-IN")).toBe("hi");
    expect(said({ en: "Hello", hi: "नमस्ते" }, "hi")).toBe("नमस्ते");
    expect(said({ en: "Hello" }, "ja")).toBe("Hello");
  });

  it("finds a video's lesson and the next lesson that has a video", () => {
    const found = lessonOf(academy, "academy-a");
    expect(found?.lesson.id).toBe("a");
    expect(found?.next?.id).toBe("c");
    expect(lessonOf(academy, "academy-c")?.next).toBeNull();
    expect(lessonOf(academy, "onboarding")).toBeNull();
  });

  it("gives each module one of the app's pictures and measures progress safely", () => {
    expect(moduleArt("compass")).toBe("compass");
    expect(moduleArt("nothing")).toBe("library");
    // A channel module shows the channel's official logo.
    expect(moduleBrand("brand:whatsapp")).toBe("whatsapp");
    expect(moduleBrand("compass")).toBeNull();
    expect(share(1, 4)).toBe(0.25);
    expect(share(0, 0)).toBe(0);
  });
});

describe("Academy search and filters", () => {
  const lessons = academy.modules[0]?.lessons ?? [];
  const find = (params: Record<string, string | string[]>) => {
    const f = readFilter(params, academy.levels, academy.tags);
    return lessons.filter((l) => matches(l, f, academy.tags)).map((l) => l.id);
  };

  it("reads only known levels and tags from the address", () => {
    expect(
      readFilter(
        { level: "guru", tag: ["roas", "nope", "roas"], q: "x" },
        academy.levels,
        academy.tags,
      ),
    ).toEqual({
      q: "x",
      level: null,
      tags: ["roas"],
    });
  });

  it("finds by an alias, a transliteration and a level, ANDed across facets and ORed within tags", () => {
    expect(find({ q: "Return on ad spend" })).toEqual(["a", "c"]);
    expect(find({ q: "व्हाट्सऐप" })).toEqual(["b", "c"]);
    expect(find({ level: "beginner", tag: ["whatsapp"] })).toEqual(["c"]);
    expect(find({ tag: ["roas", "whatsapp"] })).toEqual(["a", "b", "c"]);
    expect(find({ q: "zzz" })).toEqual([]);
  });

  it("builds addresses that keep the rest of the filter", () => {
    const f = readFilter(
      { q: "roas", tag: "email" },
      academy.levels,
      academy.tags,
    );
    expect(filterHref("/o/1/b/2", f, { level: "expert" })).toBe(
      "/o/1/b/2/academy?q=roas&level=expert&tag=email",
    );
    expect(
      filterHref("/o/1/b/2", f, { tags: toggleTag(f, "email"), q: "" }),
    ).toBe("/o/1/b/2/academy");
  });
});

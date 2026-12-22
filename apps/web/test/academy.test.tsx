import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CourseLead, CoursePath } from "@/components/academy-course";
import { LessonWorkbook } from "@/components/academy-workbook";
import {
  type Academy,
  type Course,
  type Lesson,
  about,
  allLessons,
  canOpen,
  chapterState,
  clock,
  continueLabel,
  filterHref,
  lessonHref,
  lessonIdOf,
  lessonOfTotal,
  lessonState,
  matches,
  minutes,
  moduleArt,
  moduleBrand,
  pickLanguage,
  readFilter,
  said,
  secondsLeft,
  share,
  toggleTag,
} from "@/lib/academy";
import { NAV } from "@/lib/nav";

const video = (id: string, seconds = 120) => ({
  id,
  kind: "academy",
  title: { en: id },
  summary: { en: "" },
  languages: ["en"],
  seconds: { en: seconds },
  built_at: null,
  poster_url: null,
});

const lesson = (id: string, position: number, more: Partial<Lesson> = {}): Lesson => ({
  id,
  title: id.toUpperCase(),
  summary: `About ${id}`,
  try_segment: "objectives",
  level: "beginner",
  tags: ["roas", "budgets", "email"],
  video: video(`academy-${id}`),
  finished_at: null,
  position,
  has_workbook: false,
  ...more,
});

const ref = (l: Lesson, chapter: number, chapterTitle: string) => ({
  id: l.id,
  title: l.title,
  position: l.position,
  chapter,
  chapter_title: chapterTitle,
  has_video: Boolean(l.video),
});

// A course of two chapters: lesson 1 finished, lesson 2 is next, lesson 3 has a class but no
// video yet, lesson 4 has neither.
const one = lesson("one", 1, { finished_at: "2026-12-22T08:00:00Z", has_workbook: true });
const two = lesson("two", 2, { has_workbook: true });
const three = lesson("three", 3, { video: null, has_workbook: true });
const four = lesson("four", 4, { video: null });
const lead: Course = {
  id: "lead",
  title: "The lead course",
  summary: "One campaign, start to end.",
  chapters: [
    {
      id: "first",
      number: 1,
      title: "First things",
      summary: "Where it starts.",
      icon: "compass",
      lessons: [one, two],
    },
    {
      id: "second",
      number: 2,
      title: "Second things",
      summary: "Where it goes.",
      icon: "brand:whatsapp",
      lessons: [three, four],
    },
  ],
  finished: 1,
  total: 4,
  next_lesson: ref(two, 1, "First things"),
};

const a = lesson("a", 1);
const b = lesson("b", 2, {
  video: null,
  level: "expert",
  try_segment: "studio",
  tags: ["whatsapp", "budgets", "email"],
});
const c = lesson("c", 3, { try_segment: "calendar", tags: ["email", "whatsapp", "roas"] });
const channels: Course = {
  id: "channels",
  title: "Channel crash course",
  summary: "",
  chapters: [{ id: "basics", number: 1, title: "Basics", summary: "", icon: "compass", lessons: [a, b, c] }],
  finished: 0,
  total: 3,
  next_lesson: ref(a, 1, "Basics"),
};

const academy: Academy = {
  courses: [lead, channels],
  levels: ["beginner", "intermediate", "expert"],
  tags: [
    { id: "roas", label: "ROAS", aliases: ["return on ad spend"] },
    { id: "budgets", label: "Budgets", aliases: ["spend"] },
    { id: "email", label: "Email", aliases: ["newsletter"] },
    { id: "whatsapp", label: "WhatsApp", aliases: ["व्हाट्सऐप"] },
  ],
  paths: [],
  guides: [],
  finished: 1,
  total: 7,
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

  it("gives each chapter one of the app's pictures and measures progress safely", () => {
    expect(moduleArt("compass")).toBe("compass");
    expect(moduleArt("nothing")).toBe("library");
    // A channel chapter shows the channel's official logo.
    expect(moduleBrand("brand:whatsapp")).toBe("whatsapp");
    expect(moduleBrand("compass")).toBeNull();
    expect(share(1, 4)).toBe(0.25);
    expect(share(0, 0)).toBe(0);
  });
});

describe("Academy courses", () => {
  it("opens a lesson at its video's address, so links made before still work", () => {
    expect(lessonHref("/o/1/b/2", "brand-voice")).toBe("/o/1/b/2/academy/academy-brand-voice");
    expect(lessonHref("/o/1/b/2", "brand-voice", "hi")).toBe("/o/1/b/2/academy/academy-brand-voice?lang=hi");
    expect(lessonIdOf("academy-brand-voice")).toBe("brand-voice");
    expect(lessonIdOf("onboarding")).toBeNull();
    expect(lessonOfTotal(7, 48)).toBe("Lesson 7 of 48");
  });

  it("lists every lesson of every course in order", () => {
    expect(allLessons(academy).map((x) => `${x.course.id}/${x.chapter.number}/${x.lesson.id}`)).toEqual([
      "lead/1/one",
      "lead/1/two",
      "lead/2/three",
      "lead/2/four",
      "channels/1/a",
      "channels/1/b",
      "channels/1/c",
    ]);
  });

  it("knows what is done, what is next and what cannot be opened yet", () => {
    expect([one, two, three, four].map((l) => lessonState(l, lead.next_lesson))).toEqual([
      "done",
      "next",
      "open", // a class to work through while its video is made
      "soon", // neither a video nor a class
    ]);
    expect([one, two, three, four].map(canOpen)).toEqual([true, true, true, false]);
    expect(lead.chapters.map((ch) => chapterState(ch, lead.next_lesson))).toEqual(["current", "ahead"]);
    const done = { ...lead.chapters[0]!, lessons: [one, { ...two, finished_at: "2026-12-22T09:00:00Z" }] };
    expect(chapterState(done, ref(three, 2, "Second things"))).toBe("done");
    expect(chapterState(lead.chapters[1]!, ref(three, 2, "Second things"))).toBe("current");
  });

  it("names the button by how far the learner is", () => {
    expect(continueLabel(lead)).toBe("Continue learning");
    expect(continueLabel(channels)).toBe("Start the course");
    expect(continueLabel({ finished: 4, next_lesson: null })).toBeNull();
  });

  it("adds up the watching left only when every lesson left has its video", () => {
    expect(secondsLeft(channels, "en")).toBeNull(); // b has no video yet
    const filmed: Course = {
      ...channels,
      chapters: [
        {
          ...channels.chapters[0]!,
          lessons: [a, { ...b, video: video("academy-b", 600) }, { ...c, finished_at: "x" }],
        },
      ],
    };
    expect(secondsLeft(filmed, "en")).toBe(720); // c is finished and no longer counts
    expect(secondsLeft(filmed, "hi")).toBe(720); // no Hindi length: the English one
    expect(about(40)).toBe("about 1 min");
    expect(about(25 * 60)).toBe("about 25 min");
    expect(about(3 * 3600 + 38 * 60)).toBe("about 3 h 40 min");
    expect(about(2 * 3600 + 58 * 60)).toBe("about 3 h");
  });

  it("draws the lead course with its progress and one button to the next lesson", () => {
    const html = renderToStaticMarkup(<CourseLead base="/o/1/b/2" course={lead} lang="en" />);
    expect(html).toContain("The lead course");
    expect(html).toContain("1 of 4 finished");
    expect(html).toContain("Continue learning");
    expect(html).toContain('href="/o/1/b/2/academy/academy-two"');
    expect(html).toContain("Lesson 2, chapter 1");
    expect(html).toContain('aria-valuenow="1"');
    const fresh = renderToStaticMarkup(
      <CourseLead
        base="/o/1/b/2"
        course={{ ...lead, finished: 0, next_lesson: ref(one, 1, "First things") }}
        lang="en"
      />,
    );
    expect(fresh).toContain("Start the course");
    const all = renderToStaticMarkup(
      <CourseLead base="/o/1/b/2" course={{ ...lead, finished: 4, next_lesson: null }} lang="en" />,
    );
    expect(all).toContain("You have finished the whole course.");
    expect(all).not.toContain("Continue learning");
  });

  it("draws the path: finished ticked, the next lesson marked, and no link to a lesson with nothing to open", () => {
    const html = renderToStaticMarkup(<CoursePath base="/o/1/b/2" course={lead} lang="en" />);
    expect(html.match(/class="mos-path-step"/g)).toHaveLength(2);
    expect(html).toContain('data-state="current"');
    expect(html).toContain("Chapter 1 · 1 of 2 finished");
    const next = /<a [^>]*href="\/o\/1\/b\/2\/academy\/academy-two"[^>]*>/.exec(html)?.[0] ?? "";
    expect(next).toContain('data-state="next"');
    expect(next).toContain('aria-current="step"');
    expect(html).toContain("Up next");
    expect(html).toContain("Finished");
    // Lesson 3 has a class, so it opens and says its video is coming; lesson 4 is not a link.
    expect(html).toContain('href="/o/1/b/2/academy/academy-three"');
    expect(html.match(/Video coming soon/g)).toHaveLength(2);
    expect(html).not.toContain("academy-four");
    expect(html).toContain("tile-quiet");
  });
});

describe("A lesson's class", () => {
  const workbook = {
    language: "en",
    challenge: "Twelve seats are left.",
    brief: "We are a travel agency.\nWhat should I do first?",
    review: ["It serves the goal.", "Every number has a source."],
    practice: "On Home, find the four decisions.",
  };

  it("shows the challenge, the brief to copy, the checks and the practice, with a link that only opens a page", () => {
    const html = renderToStaticMarkup(
      <LessonWorkbook workbook={workbook} tryPage={{ label: "Home", href: "/o/1/b/2/home" }} />,
    );
    for (const words of [
      "The challenge",
      "Twelve seats are left.",
      "Give the AI this brief",
      "What should I do first?",
      "Copy the brief",
      "Check the AI&#x27;s answer",
      "Every number has a source.",
      "Practise in the app",
      "Open Home",
      "This only opens the page.",
    ])
      expect(html, words).toContain(words);
    expect(html).toContain('href="/o/1/b/2/home"');
    expect(html).toContain('lang="en"');
    expect(html.match(/<li>/g)).toHaveLength(2); // the two checks
    // The link is a plain link: no form, nothing posted.
    expect(html).not.toContain("<form");
  });

  it("reads in Hindi throughout when the lesson is in Hindi, and says so when the page is not in the menu", () => {
    const html = renderToStaticMarkup(
      <LessonWorkbook
        workbook={{ ...workbook, language: "hi", challenge: "बारह सीटें बाक़ी हैं।" }}
        tryPage={{ label: "होम", href: null }}
      />,
    );
    expect(html).toContain('lang="hi"');
    expect(html).toContain("चुनौती");
    expect(html).toContain("AI को यह ब्रीफ़ दीजिए");
    expect(html).toContain("बारह सीटें बाक़ी हैं।");
    expect(html).toContain("होम आपके मेन्यू में नहीं है।");
    expect(html).not.toContain("href=");
    expect(html).not.toContain("The challenge");
  });
});

describe("Academy search and filters", () => {
  const lessons = channels.chapters[0]?.lessons ?? [];
  const find = (params: Record<string, string | string[]>) => {
    const f = readFilter(params, academy.levels, academy.tags);
    return lessons.filter((l) => matches(l, f, academy.tags)).map((l) => l.id);
  };

  it("reads only known levels and tags from the address", () => {
    expect(readFilter({ level: "guru", tag: ["roas", "nope", "roas"], q: "x" }, academy.levels, academy.tags)).toEqual({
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
    const f = readFilter({ q: "roas", tag: "email" }, academy.levels, academy.tags);
    expect(filterHref("/o/1/b/2", f, { level: "expert" })).toBe("/o/1/b/2/academy?q=roas&level=expert&tag=email");
    expect(filterHref("/o/1/b/2", f, { tags: toggleTag(f, "email"), q: "" })).toBe("/o/1/b/2/academy");
  });
});

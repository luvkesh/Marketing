import { readFileSync } from "node:fs";
import { join } from "node:path";

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh: () => {}, replace: () => {}, push: () => {} }),
}));

import { AcademyPlayer } from "@/components/academy-player";
import { type Lesson, type Tag, type Video, matches, resumeAt, resumeValue } from "@/lib/academy";
import { en } from "@/lib/i18n/en";
import { hi } from "@/lib/i18n/hi";

const video: Video = {
  summary: {
    id: "academy-director-mindset",
    kind: "academy",
    title: { en: "You are the director now", hi: "डायरेक्टर की तरह सोचिए" },
    summary: { en: "", hi: "" },
    languages: ["en", "hi"],
    seconds: { en: 120, hi: 130 },
    built_at: null,
    poster_url: null,
  },
  tracks: ["en", "hi"].map((language) => ({
    language,
    name: language,
    seconds: 120,
    video_url: `https://s3/${language}.mp4`,
    captions_url: `https://s3/${language}.vtt`,
    chapters_url: `https://s3/${language}.chapters.vtt`,
    tall: null,
  })),
  chapters: [{ title: { en: "One", hi: "एक" }, start: { en: 0, hi: 0 } }],
};

describe("The Academy player", () => {
  it("speaks the app's language around the film", () => {
    const html = renderToStaticMarkup(
      <AcademyPlayer video={video} start="hi" locale="hi-IN" onWatched={async () => {}} />,
    );
    expect(html).toContain(hi["academy.player.chapters"]);
    expect(html).toContain(hi["academy.player.language"]);
    expect(html).toContain(hi["academy.player.marks_on_end"]);
    expect(html).not.toContain(en["academy.player.chapters"]);
  });

  it("promises marking on the end only while it can mark, and handles a film that fails", () => {
    const html = renderToStaticMarkup(<AcademyPlayer video={video} start="en" />);
    expect(html).not.toContain(en["academy.player.marks_on_end"]);
    // A film that cannot be fetched reports it on its <source>: the player listens there.
    const code = readFileSync(join(__dirname, "../components/academy-player.tsx"), "utf8");
    expect(code).toMatch(/<source[^>]*onError=\{loadFailed\}/);
    expect(code).toContain("router.refresh()");
    expect(code).toContain('role="alert"');
  });

  it("offers a phone held upright the tall copy first, in a frame of that shape", () => {
    const wide = renderToStaticMarkup(<AcademyPlayer video={{ ...video, summary: { ...video.summary, poster_url: "https://s3/poster.jpg" } }} start="en" />);
    expect(wide).toContain('poster="https://s3/poster.jpg"');
    expect(wide).not.toContain("mos-frame-tall");
    expect(wide.match(/<source/g)).toHaveLength(1);

    const html = renderToStaticMarkup(
      <AcademyPlayer
        video={{
          ...video,
          summary: { ...video.summary, poster_url: "https://s3/poster.jpg" },
          tracks: video.tracks.map((x) => ({
            ...x,
            tall: { video_url: `https://s3/${x.language}.tall.mp4`, poster_url: "https://s3/poster.tall.jpg" },
          })),
        }}
        start="en"
      />,
    );
    expect(html).toContain("mos-frame mos-frame-tall");
    // The browser takes the first <source> whose media fits, so the tall one must come first.
    const sources = [...html.matchAll(/<source[^>]*>/g)].map(([x]) => x);
    expect(sources).toHaveLength(2);
    expect(sources[0]).toContain("en.tall.mp4");
    expect(sources[1]).toContain("https://s3/en.mp4");
    expect(sources[1]).not.toContain("media=");
    // The server cannot know the screen, so it names no poster: never the wrong shape first.
    expect(html).not.toContain("poster=");
    // The player and the library's frame ask the same question of the screen.
    const query = /media="([^"]+)"/.exec(sources[0] ?? "")?.[1];
    expect(query).toBeTruthy();
    const css = readFileSync(join(__dirname, "../../../packages/ui/src/css/frame.css"), "utf8");
    expect(css).toContain(`@media ${query} {\n  .mos-frame-tall {`);
  });

  it("carries on where the same film was left in the same language, not at its very start or end", () => {
    const value = resumeValue("academy-x", "en", 72.9);
    expect(value).toBe("academy-x|en|72");
    expect(resumeAt(value, "academy-x", "en", 300)).toBe(72);
    expect(resumeAt(value, "academy-x", "hi", 300)).toBeNull();
    expect(resumeAt(value, "academy-y", "en", 300)).toBeNull();
    expect(resumeAt(resumeValue("academy-x", "en", 2), "academy-x", "en", 300)).toBeNull();
    expect(resumeAt(resumeValue("academy-x", "en", 295), "academy-x", "en", 300)).toBeNull();
    expect(resumeAt("garbage", "academy-x", "en", 300)).toBeNull();
    expect(resumeAt(value, "academy-x", "en", Number.NaN)).toBeNull();
  });
});

describe("Academy search", () => {
  const tags: Tag[] = [{ id: "testing", label: "Testing", aliases: ["ab test", "split test"] }];
  const lesson = (id: string, title: string, summary: string, own: string[] = []): Lesson =>
    ({ id, title, summary, tags: own, level: "beginner" }) as unknown as Lesson;
  const all = [
    lesson("ab", "Run an A/B test", "Compare two versions", ["testing"]),
    lesson("ai", "Meet your AI team", "The rule it never breaks, and a test"),
  ];
  const find = (q: string) => all.filter((l) => matches(l, { q, level: null, tags: [] }, tags)).map((l) => l.id);

  it("reads A/B as one word, the same as ab, and no single letter matches the start of any word", () => {
    expect(find("A/B test")).toEqual(["ab"]);
    expect(find("ab test")).toEqual(["ab"]);
    expect(find("b test")).toEqual([]); // "b" would have matched "breaks"
    expect(find("test")).toEqual(["ab", "ai"]);
  });
});

import { existsSync, readFileSync, statSync } from "node:fs";
import path, { join } from "node:path";

import { describe, expect, it } from "vitest";

import robots from "@/app/robots";
import sitemap from "@/app/sitemap";
import {
  FAQS,
  PRIVATE_PATHS,
  SITE_DESCRIPTION,
  SITE_NAME,
  SITE_TITLE,
  TOUR,
  VIDEO_TOUR,
  jsonLd,
  siteUrl,
  structuredData,
  videoPartAt,
} from "@/lib/site";
import { TEAM } from "@/lib/site-showcase";
import { JOURNEY } from "@/lib/site-story";

describe("landing page search data", () => {
  it("uses the deploy URL and refuses anything that is not a bare origin", () => {
    expect(siteUrl({ MOS_WEB_URL: "https://marketing.example.com/" })).toBe("https://marketing.example.com");
    expect(siteUrl({ MOS_WEB_URL: "javascript:alert(1)" })).toBe("http://localhost:3000");
    expect(siteUrl({})).toBe("http://localhost:3000");
  });

  it("keeps the title and description within what search results show", () => {
    expect(SITE_TITLE.length).toBeLessThanOrEqual(70);
    expect(SITE_DESCRIPTION.length).toBeGreaterThanOrEqual(120);
    expect(SITE_DESCRIPTION.length).toBeLessThanOrEqual(230);
  });

  it("describes the software and every FAQ answer in structured data", () => {
    const data = structuredData("https://marketing.example.com") as { "@graph": { "@type": string }[] };
    const types = data["@graph"].map((n) => n["@type"]);
    expect(types).toEqual(["Organization", "WebSite", "SoftwareApplication", "VideoObject", "FAQPage"]);
    const faq = data["@graph"][4] as unknown as { mainEntity: unknown[] };
    expect(faq.mainEntity).toHaveLength(FAQS.length);
    // No invented ratings or customer counts.
    expect(JSON.stringify(data)).not.toMatch(/"(aggregateRating|review|offers)":/);
  });

  it("cannot close its script tag", () => {
    expect(jsonLd({ a: "</script><script>x()</script>" })).not.toContain("</script>");
  });

  it("lets crawlers index the landing page only", () => {
    process.env.MOS_WEB_URL = "https://marketing.example.com";
    const r = robots();
    const rules = Array.isArray(r.rules) ? r.rules[0] : r.rules;
    expect(rules?.allow).toBe("/");
    expect(rules?.disallow).toEqual(PRIVATE_PATHS);
    expect(PRIVATE_PATHS).toEqual(expect.arrayContaining(["/o/", "/admin/", "/auth/"]));
    expect(r.sitemap).toBe("https://marketing.example.com/sitemap.xml");
    expect(sitemap().map((e) => e.url)).toEqual(["https://marketing.example.com/"]);
    delete process.env.MOS_WEB_URL;
  });

  it("has an audio tour that covers every feature in short, honest steps", () => {
    const targets = TOUR.map((s) => s.target);
    expect(new Set(targets).size).toBe(targets.length);
    for (const s of JOURNEY) expect(targets).toContain(`step-${s.id}-title`);
    for (const step of TOUR) {
      expect(step.say.length).toBeLessThanOrEqual(200);
      expect(step.say).not.toMatch(/\d|guarantee|best|#1|customers love/i);
    }
  });

  it("describes the product tour video to search engines with its real files", () => {
    const data = structuredData("https://marketing.example.com") as { "@graph": Record<string, unknown>[] };
    const video = data["@graph"].find((n) => n["@type"] === "VideoObject");
    expect(video).toMatchObject({
      name: VIDEO_TOUR.title,
      thumbnailUrl: ["https://marketing.example.com/landing/tour-poster.webp"],
      contentUrl: "https://marketing.example.com/landing/tour.mp4",
      duration: "PT117.5S",
      transcript: VIDEO_TOUR.parts.map((p) => p.say).join(" "),
      uploadDate: "2026-12-20T00:00:00+05:30",
    });
    const software = data["@graph"].find((n) => n["@type"] === "SoftwareApplication");
    expect(software?.image).toBe("https://marketing.example.com/landing/tour-poster.webp");
  });

  it("keeps the tour video light, in order and honest", () => {
    // The page must stay fast: a video file is only fetched when the video is watched. The sharp
    // file goes to wide screens only; the phone copy, the spare format and the first picture stay small.
    // The limits are bytes for each second of film, and they are the ones the 36-second tour was held
    // to (6 MB sharp, 2 MB phone and spare). The owner then asked for a story of up to two minutes, so
    // the files are longer and heavier, but a second of film may not cost more than it did. The whole
    // film has a ceiling too, so a longer cut cannot grow without anyone deciding it.
    const read = (file: string) => readFileSync(path.join(process.cwd(), "public", file));
    const size = (file: string) => statSync(path.join(process.cwd(), "public", file)).size;
    const SHARP_BYTES_A_SECOND = 6_000_000 / 36;
    const SMALL_BYTES_A_SECOND = 2_000_000 / 36;
    expect(VIDEO_TOUR.seconds).toBeLessThan(120);
    expect(size(VIDEO_TOUR.mp4)).toBeLessThanOrEqual(VIDEO_TOUR.seconds * SHARP_BYTES_A_SECOND);
    expect(size(VIDEO_TOUR.small)).toBeLessThanOrEqual(VIDEO_TOUR.seconds * SMALL_BYTES_A_SECOND);
    expect(size(VIDEO_TOUR.webm)).toBeLessThanOrEqual(VIDEO_TOUR.seconds * SMALL_BYTES_A_SECOND);
    expect(size(VIDEO_TOUR.mp4)).toBeLessThanOrEqual(14_000_000);
    expect(size(VIDEO_TOUR.small)).toBeLessThanOrEqual(6_000_000);
    expect(size(VIDEO_TOUR.webm)).toBeLessThanOrEqual(6_000_000);
    expect(size(VIDEO_TOUR.poster)).toBeLessThanOrEqual(120_000);
    // The owner found a 1600-wide film "a bit low-res": the sharp file is as large as the page says,
    // and the phone copy is the same shape. An MP4 keeps the picture's size 24 bytes into the "avc1"
    // entry of its sample table ("stsd").
    const picture = (file: string) => {
      const bytes = read(file);
      const at = bytes.indexOf(Buffer.from("avc1", "latin1"), bytes.indexOf(Buffer.from("stsd", "latin1"))) + 4 + 24;
      return { width: bytes.readUInt16BE(at), height: bytes.readUInt16BE(at + 2) };
    };
    expect(picture(VIDEO_TOUR.mp4)).toEqual({ width: VIDEO_TOUR.width, height: VIDEO_TOUR.height });
    expect(VIDEO_TOUR.width).toBeGreaterThanOrEqual(1920);
    const small = picture(VIDEO_TOUR.small);
    expect(small.width).toBeGreaterThanOrEqual(1280);
    expect(small.width * VIDEO_TOUR.height).toBe(small.height * VIDEO_TOUR.width);
    // The page offers "Turn sound on", so every file must really carry a sound track.
    const holds = (file: string, mark: string) => read(file).includes(Buffer.from(mark, "latin1"));
    expect(holds(VIDEO_TOUR.mp4, "mp4a")).toBe(true);
    expect(holds(VIDEO_TOUR.small, "mp4a")).toBe(true);
    expect(holds(VIDEO_TOUR.webm, "OpusHead")).toBe(true);
    // The limits for each second lean on the length the page states, so the files must really be that
    // long: an MP4 keeps its time scale and its length in the "mvhd" box.
    const length = (file: string) => {
      const bytes = read(file);
      const at = bytes.indexOf(Buffer.from("mvhd", "latin1")) + 4;
      return bytes.readUInt8(at) === 1
        ? Number(bytes.readBigUInt64BE(at + 24)) / bytes.readUInt32BE(at + 20)
        : bytes.readUInt32BE(at + 16) / bytes.readUInt32BE(at + 12);
    };
    expect(Math.abs(length(VIDEO_TOUR.mp4) - VIDEO_TOUR.seconds)).toBeLessThan(0.5);
    expect(Math.abs(length(VIDEO_TOUR.small) - VIDEO_TOUR.seconds)).toBeLessThan(0.5);

    // The owner (2026-12-20): "It does not say 'Super Grow OS' after there's a calmer way."
    expect(VIDEO_TOUR.parts.find((p) => p.title === "There's a calmer way.")?.say).toContain(`Meet ${SITE_NAME}`);
    // The owner, of the next cut: "show the profiles of all the newly created agents. Stating that you get
    // the power of all agents - each one solving a problem". The film shows a profile card for every agent
    // in TEAM (the same list as the page's AI team band), and the voice says so right after the name.
    const team = VIDEO_TOUR.parts.findIndex((p) => p.title === "The power of every agent.");
    expect(team).toBe(VIDEO_TOUR.parts.findIndex((p) => p.title === "There's a calmer way.") + 1);
    expect(VIDEO_TOUR.parts[team]?.say).toMatch(/the power of every agent.*each one solving one problem/i);
    // These are the profile cards as they are drawn in the film (role, and the one job it does). When the
    // team or a line changes, this fails: draw the film's team scene again, then change this list.
    expect(TEAM.map((agent) => `${agent.role}: ${agent.does}`)).toEqual([
      "Strategist: Turns your goals into a plan for the month.",
      "Market researcher: Studies your market, rivals and customers.",
      "Search analyst: Finds what people search for before they buy.",
      "Ideas scout: Spots what is worth talking about next.",
      "Copywriter: Writes pages, emails and ads in your voice.",
      "Social writer: Shapes each piece for every channel.",
      "Brand guardian: Checks every word against your rules.",
      "SEO strategist: Lines up the fixes your website needs.",
      "Community manager: Sorts every comment and drafts your reply.",
      "Data analyst: Explains your numbers in plain words.",
      "Assistant: Answers anything. Takes jobs from you in chat.",
    ]);
    const starts = VIDEO_TOUR.parts.map((p) => p.start);
    expect(starts[0]).toBe(0);
    expect([...starts].sort((a, b) => a - b)).toEqual(starts);
    expect(new Set(starts).size).toBe(starts.length);
    expect(Math.max(...starts)).toBeLessThan(VIDEO_TOUR.seconds);
    for (const part of VIDEO_TOUR.parts) {
      expect(part.title.length).toBeLessThanOrEqual(40);
      expect(part.text.length).toBeLessThanOrEqual(110);
      // What the voice says is one or two spoken sentences, and under the same honesty rule.
      expect(part.say.length).toBeLessThanOrEqual(120);
      expect(`${part.title} ${part.text} ${part.say}`).not.toMatch(/\d|guarantee|best|#1|customers love/i);
    }
  });

  it("knows which part of the video is on screen", () => {
    expect(videoPartAt(0)?.title).toBe("Marketing never stops.");
    expect(videoPartAt(1.87)?.title).toBe("Marketing never stops.");
    expect(videoPartAt(1.875)?.title).toBe("So much to do.");
    expect(videoPartAt(15)?.title).toBe("There's a calmer way.");
    expect(videoPartAt(21)?.title).toBe("The power of every agent.");
    expect(videoPartAt(36)?.title).toBe("Give it your website.");
    expect(videoPartAt(61)?.title).toBe("Or let routine work run by itself.");
    expect(videoPartAt(82)?.title).toBe("Approve with one click.");
    expect(videoPartAt(93)?.title).toBe("See what's growing, and what isn't.");
    expect(videoPartAt(96)?.title).toBe("Straight from your own accounts.");
    expect(videoPartAt(117.4)?.title).toBe("Marketing that runs itself.");
    expect(videoPartAt(-1)).toBeUndefined();
  });

  it("has a recording of every tour part, made from the words shown", () => {
    const dir = join(__dirname, "..", "public");
    // The words each file was recorded from: change a part's words and it must be recorded again.
    const words = JSON.parse(readFileSync(join(dir, "landing", "tour", "words.json"), "utf8")) as Record<string, string>;
    expect(Object.keys(words).sort()).toEqual(TOUR.map((s) => s.audio).sort());
    for (const step of TOUR) {
      expect(step.audio).toMatch(/^\/landing\/tour\/[a-z-]+\.mp3$/);
      const file = join(dir, step.audio);
      expect(existsSync(file), step.audio).toBe(true);
      // Loaded only when the visitor asks, but still small enough for a phone.
      expect(statSync(file).size, step.audio).toBeLessThan(120_000);
      expect(words[step.audio], step.audio).toBe(step.say);
    }
  });
});

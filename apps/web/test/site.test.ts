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
  SITE_OPEN_GRAPH,
  SITE_TITLE,
  TOUR,
  VIDEO_TOUR,
  jsonLd,
  siteUrl,
  structuredData,
  videoPartAt,
} from "@/lib/site";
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
    // The Host line holds a host name, and the sitemap lists the page as its canonical link
    // does (Next writes the root without a slash) (t1-13).
    expect(r.host).toBe("marketing.example.com");
    expect(sitemap().map((e) => e.url)).toEqual(["https://marketing.example.com"]);
    delete process.env.MOS_WEB_URL;
  });

  it("lets each page's own title and description go into its link preview (t1-12)", async () => {
    const root = (await import("@/app/layout")).generateMetadata();
    expect(root.openGraph).toEqual(SITE_OPEN_GRAPH);
    expect(root.openGraph).not.toHaveProperty("url");
    expect(root.openGraph).not.toHaveProperty("title");
    expect(root.twitter).not.toHaveProperty("title");
    const landing = (await import("@/app/page")).generateMetadata();
    expect(landing.openGraph).toMatchObject({ url: "/", siteName: SITE_NAME });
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
      duration: "PT90S",
      transcript: VIDEO_TOUR.parts.map((p) => p.say).join(" "),
      uploadDate: "2026-12-29T00:00:00+05:30",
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
    // The owner wants this film "under 2mins" (2026-12-20) and found a 50-second cut "too short" (2026-12-29).
    expect(VIDEO_TOUR.seconds).toBeGreaterThan(60);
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

    // The name is said and shown early (the owner, 2026-12-20, missed it in an earlier cut), and again at the end.
    const named = VIDEO_TOUR.parts.find((p) => p.title === `This is ${SITE_NAME}.`);
    expect(named?.start).toBeLessThan(10);
    expect(named?.say).toContain(`This is ${SITE_NAME}.`);
    expect(VIDEO_TOUR.parts.at(-1)?.say).toContain(SITE_NAME);
    // What the film must never leave out while it says the work is done for you: a person says yes, and sets the limits.
    const said = VIDEO_TOUR.parts.map((p) => p.say).join(" ");
    expect(said).toMatch(/You just say yes\./);
    expect(said).toMatch(/inside the limits you set/);
    // And no promise about spending: ad platforms report late and may run a little over (mos/ads/spend_checks.py).
    expect(said).not.toMatch(/never a rupee|never (go|spend)s? over/i);
    // What the owner missed in the 50-second cut, or had asked for in an earlier round, and must not go again.
    expect(said).toMatch(/army of experts/);
    expect(said).toMatch(/the language your customers speak/);
    expect(said).toMatch(/if a number drops/);
    // It names no role the app does not have (the owner, 2026-12-20, chose "Only agents the app has").
    expect(VIDEO_TOUR.parts.map((p) => `${p.title} ${p.text} ${p.say}`).join(" ")).not.toMatch(/designer|ads manager|media buyer|video producer/i);
    // Simple: a part's title is a few words, and the whole film is told in about two words a second at most.
    for (const part of VIDEO_TOUR.parts) expect(part.title.split(" ").length).toBeLessThanOrEqual(5);
    expect(said.split(/\s+/).length).toBeLessThanOrEqual(VIDEO_TOUR.seconds * 2);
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
    expect(videoPartAt(4.19)?.title).toBe("Marketing never stops.");
    expect(videoPartAt(4.2)?.title).toBe("Now, you can.");
    expect(videoPartAt(13)?.title).toBe("An army of experts.");
    expect(videoPartAt(24)?.title).toBe("It learns your business.");
    expect(videoPartAt(27)?.title).toBe("It plans your month.");
    expect(videoPartAt(42)?.title).toBe("You just say yes.");
    expect(videoPartAt(66)?.title).toBe("Always inside your limits.");
    expect(videoPartAt(89.9)?.title).toBe("Marketing that runs itself.");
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

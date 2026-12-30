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
import { LEVELS } from "@/lib/autonomy";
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
      duration: "PT119.375S",
      transcript: VIDEO_TOUR.parts.map((p) => p.say).join(" "),
      uploadDate: "2026-12-21T00:00:00+05:30",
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
    // The owner, of the third cut: "show the profiles of all the newly created agents". Then, of the cut
    // that said "each one solving one problem": that "does not sound positive as it sounds like they are
    // under-powered. Rather say, You get an 'army of resources'", show three "together on 1 screen", "Then
    // show all the other agents together". So the voice says an army of experts right after the name.
    // The owner, of the fifth cut: "You get the idea voiceover is still not having the effect. It's like an
    // excited rhetorical question." So the line ends as a question; the recording goes up on "right?".
    expect(VIDEO_TOUR.parts.find((p) => p.title === "And many more.")?.say).toMatch(/You get the idea, right\?$/);
    // And of their note ten (a number that drops goes "directly from reports to action screen"): the weekly
    // part shows that step, and promises places to start, not a found cause (the app says the same).
    expect(VIDEO_TOUR.parts.find((p) => p.title === "A number dropped? Fix it from here.")?.say).toMatch(/where it fell, and what you can do/);
    // The owner (2026-12-20): "Add an option to create multi lingual and multi currency content and
    // regional Indian conent and promote in specific geographic locations. On the main app and also add in
    // the presentation style and video." So a setup part adds a market: its own language and currency.
    // The scene shows a person's version, not the AI drafts the app switched on after it was filmed, and
    // the film's words say only what its screens show.
    const market = VIDEO_TOUR.parts.find((p) => p.title === "Selling in more places? Add a market.");
    expect(market?.say).toMatch(/own language and currency/);
    expect(market?.text).toMatch(/approved by a person.*states and cities/);
    expect(`${market?.text} ${market?.say}`).not.toMatch(/\bAI\b|translat|automatic/i);
    const team = VIDEO_TOUR.parts.findIndex((p) => p.title === "An army of experts.");
    expect(team).toBe(VIDEO_TOUR.parts.findIndex((p) => p.title === "There's a calmer way.") + 1);
    expect(VIDEO_TOUR.parts[team]?.say).toMatch(/an army of experts.*master of its craft/i);
    const words = VIDEO_TOUR.parts.map((p) => `${p.title} ${p.text} ${p.say}`).join(" ");
    expect(words).not.toMatch(/one problem|only one|just one/i);
    // The three that stand together are agents the app really has (the owner chose "Only agents the app
    // has" when asked): each is a role in TEAM. The film names no role that is not there. Pictures, short
    // videos and ads are said as work the team does.
    const few = VIDEO_TOUR.parts[team + 1];
    expect(few?.title).toBe("Meet a few of them.");
    const roles = TEAM.map((agent) => agent.role.toLowerCase());
    for (const role of ["copywriter", "social writer", "data analyst"]) {
      expect(roles).toContain(role);
      expect(few?.text.toLowerCase()).toContain(role);
    }
    expect(few?.say).toMatch(/copywriter.*social writer.*analyst/i);
    expect(VIDEO_TOUR.parts[team + 2]?.say).toMatch(/many more.*pictures.*short videos.*ads/i);
    expect(words).not.toMatch(/designer|ads manager|media buyer|video producer/i);
    // The owner, of the fourth cut: "Daily Check in - clarity that this is required at the beginning or if
    // user keeps control with them. Not in level 5." So the step's card says when the check-in is needed,
    // in the voice and on the picture, and that the top level acts on its own (inside the owner's limits,
    // which is the app's own name for that level: lib/autonomy.ts).
    const daily = VIDEO_TOUR.parts.find((p) => p.title === "Step three: your daily check-in.");
    expect(daily?.say).toMatch(/at the start, or while you keep control/i);
    expect(daily?.text).toMatch(/top level acts on its own, within your limits/i);
    expect(LEVELS[Math.max(...Object.keys(LEVELS).map(Number))]?.name).toBe("Act within limits");
    // These are the agents as they are drawn in the film (the three with their role and line, the others
    // with their role). When the team or a line changes, this fails: draw the film's team scene again,
    // then change this list. The film's "Assistant" is Chief MO, which the page now shows apart from the
    // team, between you and it (CHIEF in lib/site-showcase.ts, owner 2026-12-30).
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
    expect(videoPartAt(21)?.title).toBe("An army of experts.");
    expect(videoPartAt(23.75)?.title).toBe("Meet a few of them.");
    expect(videoPartAt(31)?.title).toBe("And many more.");
    expect(videoPartAt(37.4)?.title).toBe("And many more.");
    expect(videoPartAt(38)?.title).toBe("Step one: set it up, once.");
    expect(videoPartAt(41)?.title).toBe("Give it your website.");
    expect(videoPartAt(54)?.title).toBe("Selling in more places? Add a market.");
    expect(videoPartAt(66)?.title).toBe("Start with suggestions only.");
    expect(videoPartAt(80)?.title).toBe("Step three: your daily check-in.");
    expect(videoPartAt(89)?.title).toBe("Approve with one click.");
    expect(videoPartAt(101)?.title).toBe("See what's growing, and what isn't.");
    expect(videoPartAt(103)?.title).toBe("A number dropped? Fix it from here.");
    expect(videoPartAt(108)?.title).toBe("A whole month, planned.");
    expect(videoPartAt(119.3)?.title).toBe("Marketing that runs itself.");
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

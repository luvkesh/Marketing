/**
 * Films the motion scenes (motion/motion.js): for each job, lays the scene out in Chromium,
 * steps its clock one frame at a time and pipes JPEG frames to ffmpeg, so every frame is
 * exactly where the plan says it is, however slow the machine.
 *
 *   node motion.mjs <jobs.json>
 *
 * jobs: [{ out: ".../scene.mp4", fps, px, spec: { template, data, at, dur, lang, shape,
 *          icons: [names], photos: {name: path} } }]
 * shape is "wide" (1920 x 1080), "tall" (1080 x 1920) or "square" (1080 x 1080); px is the
 * device pixels per layout pixel (2 films the wide scene at 3840 x 2160 for the 4K master).
 * Every job of one call has the same shape and px.
 *
 * Writes <out> and <out>.json ({frames, kept, problems}); a scene whose text runs out of its
 * box or off the screen is a problem (owner, 2026-12-21: no UI slip-ups in a video).
 *
 * Not every frame is filmed. While something moves fast (window.busy() in motion.js: an
 * entrance, a count, a chart drawing itself) each frame is; in the calm stretches between,
 * where only the slow light moves, one frame in CALM is, and the film maker blends
 * the ones between (mosvideo/film.py). `kept` lists the film frames that are in the clip,
 * in order. A 4K frame costs about four times a 1080p one, and most of a scene is calm.
 */
import { spawn } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { HERE, SERIF, SERIF_UP, SORA, b64, icon, require } from "./art.mjs";

const { chromium } = require("@playwright/test");

const SIZES = { wide: [1920, 1080], tall: [1080, 1920], square: [1080, 1080] };
// Where a scene may stand, top and bottom (the same as FRAME in motion.js).
const FRAME = { wide: [0, 1080], tall: [220, 1590], square: [0, 1080] };
const CALM = Math.max(1, Number(process.env.MOSVIDEO_MOTION_CALM ?? 6));

const face = (family, data, extra) => (data ? `@font-face { font-family: "${family}"; src: url(data:font/woff2;base64,${data}) format("woff2"); ${extra} }` : "");
const PAGE = `<!doctype html><html><meta charset="utf-8"><style>
${face("Sora Variable", SORA, "font-weight: 100 800;")}
${face("Instrument Serif", SERIF_UP, "font-style: normal;")}
${face("Instrument Serif", SERIF, "font-style: italic;")}
${readFileSync(path.join(HERE, "motion/motion.css"), "utf8")}
</style><body><div id="stage"></div><script>${readFileSync(path.join(HERE, "motion/motion.js"), "utf8")}</script><script>${readFileSync(path.join(HERE, "motion/story.js"), "utf8")}</script></body></html>`;

// Text that does not fit: an element whose content is wider or taller than its box, or that
// leaves the frame. Checked at the scene's last frame, when everything is in.
const OVERFLOW = ([W, H]) => {
  const out = [];
  const stage = document.getElementById("stage");
  const hidden = (e) => { const c = getComputedStyle(e); return c.opacity === "0" || c.visibility === "hidden"; };
  // Words first: one that ends at the frame's edge is cut.
  const shown = (e) => { for (; e && e !== stage; e = e.parentElement) if (hidden(e)) return false; return true; };
  const words = document.createTreeWalker(stage, NodeFilter.SHOW_TEXT);
  for (let n = words.nextNode(); n; n = words.nextNode()) {
    const e = n.parentElement;
    if (!n.textContent.trim() || e.closest(".screen, .track") || !shown(e)) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    const r = range.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    if (r.right > W + 1 || r.bottom > H + 1 || r.left < -1 || r.top < -1) out.push(`"${n.textContent.trim().slice(0, 50)}" is cut by the edge of the frame`);
    const card = e.closest(".hud.scard, .hud.bubble")?.getBoundingClientRect();
    if (card && (r.right > card.right - 6 || r.left < card.left + 6 || r.bottom > card.bottom || r.top < card.top)) out.push(`"${n.textContent.trim().slice(0, 50)}" does not fit on its card`);
  }
  // A logo or icon keeps its proportions, so a wide one in a square place is drawn as a thin line.
  for (const i of stage.querySelectorAll("img:not(.ph)")) {
    const fit = (i.naturalWidth / i.naturalHeight) * (i.clientHeight / i.clientWidth);
    if (fit > 1.5 || fit < 1 / 1.5) out.push(`a logo or icon (${i.className}) is the wrong shape for its place`);
  }
  for (const e of document.querySelectorAll("#stage *")) {
    if ((!e.childElementCount && !e.textContent.trim()) || e.closest(".back") || e.matches(".page, .kinetic, .quote")) continue;
    const r = e.getBoundingClientRect();
    if (r.width < 2 || r.height < 2 || hidden(e)) continue;
    const label = (e.textContent || "").trim().slice(0, 50);
    if (e.closest(".screen") === null && (r.right > W + 1 || r.bottom > H + 1 || r.left < -1 || r.top < -1)) out.push(`"${label}" runs off the screen`);
    if (["DIV", "SPAN", "BLOCKQUOTE", "H1", "B", "P", "SMALL"].includes(e.tagName) && !e.classList.contains("track") && !e.classList.contains("w") && !e.closest(".track")) {
      if (e.scrollWidth > e.clientWidth + 2 && getComputedStyle(e).overflow !== "visible") out.push(`"${label}" is cut off`);
    }
    if (e.closest(".screen") && !e.closest(".track") && !e.classList.contains("media") && !e.closest(".media")) {
      const s = e.closest(".screen").getBoundingClientRect();
      if (r.bottom > s.bottom + 1 || r.right > s.right + 1) out.push(`"${label}" runs off the phone screen`);
    }
  }
  // Two text boxes on top of each other (not inside each other) are a slip as well.
  const boxes = [...document.querySelectorAll("#stage .glass, #stage .title, #stage .kicker, #stage .source, #stage .stat, #stage .stat-label, #stage .bars, #stage .verdict, #stage .phone, #stage .callout, #stage .hud:not(.stamp)")]
    .filter((e) => !hidden(e)).map((e) => {
      // A line of an acted scene may be set in a box wider than its words.
      const r = e.getBoundingClientRect(), w = e.classList.contains("big") && window.M.ink ? window.M.ink(e)[0] : r.width, x = (r.left + r.right) / 2;
      return [e, { left: x - w / 2, right: x + w / 2, top: r.top, bottom: r.bottom }];
    });
  for (let i = 0; i < boxes.length; i++)
    for (let j = i + 1; j < boxes.length; j++) {
      const [a, ra] = boxes[i], [b, rb] = boxes[j];
      if (a.contains(b) || b.contains(a) || a.classList.contains("callout") || b.classList.contains("callout")) continue;
      const w = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left), h = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
      if (w > 6 && h > 6) out.push(`"${a.textContent.trim().slice(0, 30)}" overlaps "${b.textContent.trim().slice(0, 30)}"`);
    }
  return [...new Set(out)];
};

// The space above everything that is shown and the space below it, inside the part of the frame
// the scene may stand in (the tall film's top and bottom belong to the apps).
const ROOM = ([lo, hi]) => {
  let top = Infinity, bottom = -Infinity;
  const see = (r) => { if (r.width > 2 && r.height > 2) { top = Math.min(top, r.top); bottom = Math.max(bottom, r.bottom); } };
  for (const e of document.querySelectorAll("#stage .glass, #stage .phone, #stage .q-logo img")) see(e.getBoundingClientRect());
  const words = document.createTreeWalker(document.querySelector("#stage .page"), NodeFilter.SHOW_TEXT);
  for (let n = words.nextNode(); n; n = words.nextNode()) {
    if (!n.textContent.trim() || n.parentElement.closest(".screen, .chart")) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    see(range.getBoundingClientRect());
  }
  return [top - lo, hi - bottom];
};

/** As much space above a scene as below it (owner, 2026-12-27: "The videos have a lot of top
 * margin and not enough bottom margin. Why this imbalance?"). A few pixels are the letters' own. */
async function uneven(page, frame) {
  const [above, below] = (await page.evaluate(ROOM, frame)).map(Math.round);
  return Math.abs(above - below) > 30 ? [`${above} px of space above and ${below} px below`] : [];
}

// Where every word stands, to compare two moments of a calm stretch.
const PLACES = () => {
  const out = [];
  const words = document.createTreeWalker(document.getElementById("stage"), NodeFilter.SHOW_TEXT);
  for (let n = words.nextNode(); n; n = words.nextNode()) {
    if (!n.textContent.trim()) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    const r = range.getBoundingClientRect();
    out.push([n.textContent.trim().slice(0, 40), r.left, r.top, r.width]);
  }
  return out;
};

/** Words that have arrived stand still. One that goes on moving by a hair is drawn afresh in
 * every frame, each letter on its own nearest pixel, and the letters shake (owner, 2026-12-27:
 * "in all the videos, the alphabets / letters in the text are shaking. This is a serious bug!"). */
async function restless(page, calm, fps) {
  const out = new Set();
  // The middle and both ends of the calm time are enough: what creeps, creeps throughout.
  for (const i of new Set([calm[0], calm[calm.length >> 1], calm[calm.length - 1]])) {
    if (i == null) continue;
    await page.evaluate((t) => window.render(t), i / fps);
    const before = await page.evaluate(PLACES);
    await page.evaluate((t) => window.render(t), (i + CALM) / fps);
    const after = await page.evaluate(PLACES);
    before.forEach(([words, ...at], k) => {
      if (after[k]?.[0] === words && at.some((v, j) => Math.abs(v - after[k][j + 1]) > 0.005)) out.add(`"${words}" moves while it is read`);
    });
  }
  return [...out];
}

// Boxes one under another keep one space between them (owner, 2026-12-27: "here the spacing is
// inconsistent"), and no words stand on anybody's face.
const STANDS = (t) => {
  const out = [], label = (e) => e.textContent.trim().slice(0, 30);
  const seen = [...document.querySelectorAll("#stage .hud:not(.tag):not(.sign):not([data-over])")]
    .filter((e) => { const c = getComputedStyle(e); return c.opacity > 0.5 && c.visibility !== "hidden"; })
    .map((e) => {
      const b = e.getBoundingClientRect(), [w, h] = window.M.ink?.(e) ?? [b.width, b.height], x = (b.left + b.right) / 2, y = (b.top + b.bottom) / 2;
      return { e, r: { left: x - w / 2, right: x + w / 2, top: y - h / 2, bottom: y + h / 2 } };
    });
  const cards = seen.filter(({ e }) => e.classList.contains("scard")).sort((a, b) => a.r.top - b.r.top);
  for (let i = 0; i + 2 < cards.length; i++) {
    const three = cards.slice(i, i + 3), mid = three.map(({ r }) => (r.left + r.right) / 2);
    if (Math.max(...mid) - Math.min(...mid) > 20) continue;
    const [a, b] = [three[1].r.top - three[0].r.bottom, three[2].r.top - three[1].r.bottom].map(Math.round);
    if (Math.max(a, b) < 120 && Math.abs(a - b) > 4) out.push(`the cards around "${label(three[1].e)}" have ${a} px of space above and ${b} px below`);
  }
  for (const h of window.M.heads?.(t) ?? [])
    for (const { e, r } of seen) {
      const w = Math.min(r.right, h.right) - Math.max(r.left, h.left), v = Math.min(r.bottom, h.bottom) - Math.max(r.top, h.top);
      if (w > 0 && v > 0 && (w * v) / ((h.right - h.left) * (h.bottom - h.top)) > 0.15) out.push(`"${label(e)}" stands on the head of ${h.who}`);
    }
  return out;
};

// Words that lie on a picture or a painted sign, or a card that hides part of one: how much of the smaller of the
// two is under the other. Not a fault by itself (a word may belong on a box), so it is only
// listed, for somebody to look at (`stills --laid`). So is a face cut by the frame.
const LAID = (t) => {
  const out = [];
  const words = [...document.querySelectorAll("#stage .hud")].filter((e) => { const c = getComputedStyle(e); return c.opacity > 0.5 && c.visibility !== "hidden"; });
  for (const e of words) {
    const b = e.getBoundingClientRect(), [w, h] = window.M.ink?.(e) ?? [b.width, b.height], x = (b.left + b.right) / 2, y = (b.top + b.bottom) / 2;
    const r = { left: x - w / 2, top: y - h / 2 };
    for (const p of [...(window.M.pictures?.(t) ?? []), ...(window.M.signs?.(t) ?? [])]) {
      let hit = 0;
      for (let i = 0; i < 40; i++) for (let j = 0; j < 16; j++) hit += p.on((r.left + ((i + 0.5) / 40) * w - p.left) / p.w, (r.top + ((j + 0.5) / 16) * h - p.top) / p.h) ? 1 : 0;
      const over = (hit / 640) * w * h, part = over / Math.min(w * h, p.share * p.w * p.h);
      if (part > (/^(icon-|minibus|director-chair|gavel|stamp|target|weight)/.test(p.who) ? 0.04 : 0.02)) out.push({ words: e.textContent.trim().slice(0, 40), kind: e.className.replace("hud ", "").split(" ")[0], who: p.who, part: Math.round(part * 100), t });
    }
  }
  // A face, or an icon, that the frame cuts: a figure may stand half outside, its face may not.
  const icons = (window.M.pictures?.(t) ?? []).filter((p) => p.who.startsWith("icon-")).map((p) => ({ who: p.who, left: p.left, right: p.left + p.w, top: p.top, bottom: p.top + p.h }));
  for (const h of [...(window.M.heads?.(t) ?? []), ...icons]) {
    const wide = Math.max(0, Math.min(h.right, innerWidth) - Math.max(h.left, 0)), high = Math.max(0, Math.min(h.bottom, innerHeight) - Math.max(h.top, 0));
    const lost = 1 - (wide * high) / ((h.right - h.left) * (h.bottom - h.top));
    if (lost > 0.08) out.push({ words: "", kind: "edge", who: h.who, part: Math.round(lost * 100), t });
  }
  return out;
};

/** In an acted scene words come and go, so what does not fit is looked for just before each
 * goes, and at the end. Its pictures fill the frame, so there is no space above or below to
 * compare; but in the tall film its words, too, keep to the part the apps leave free. */
async function acted(page, spec, size, keep) {
  const goes = await page.evaluate(() => [...document.querySelectorAll("#stage .hud[data-out]")].map((e) => Number(e.dataset.out) - 0.3));
  const [lo, hi] = FRAME[spec.shape ?? "wide"], out = new Set();
  for (const t of [...new Set([...goes, spec.dur])]) {
    await page.evaluate((x) => window.render(x), t);
    const before = out.size;
    for (const p of await page.evaluate(OVERFLOW, size)) out.add(p);
    const low = await page.evaluate(([a, b]) => [...document.querySelectorAll("#stage .hud")].filter((e) => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return c.opacity !== "0" && c.visibility !== "hidden" && (r.top < a - 1 || r.bottom > b + 1); }).map((e) => e.textContent.trim().slice(0, 50)), [lo, hi]);
    for (const w of low) out.add(`"${w}" stands where the apps put their own buttons`);
    for (const p of await page.evaluate(STANDS, t)) out.add(p);
    // The moment a fault was found at, to look at (`mosvideo stills`).
    if (keep && out.size > before) await page.screenshot({ path: `${keep}.fault-${t.toFixed(1)}s.jpg`, type: "jpeg", quality: 82 });
  }
  return [...out];
}

/** Everything wrong with a scene that stands at its end. */
async function faults(page, spec, size, calm, fps, keep = null) {
  const layout = spec.template === "story" ? await acted(page, spec, size, keep) : [...(await page.evaluate(OVERFLOW, size)), ...(await uneven(page, FRAME[spec.shape ?? "wide"]))];
  return [...layout, ...(await restless(page, calm, fps))];
}

async function film(page, job, size) {
  const { spec, out } = job;
  const fps = job.fps ?? 30;
  const icons = Object.fromEntries((spec.icons ?? []).map((n) => [n, icon(n)]));
  const photos = Object.fromEntries(Object.entries(spec.photos ?? {}).map(([n, f]) => [n, `data:image/jpeg;base64,${b64(f)}`]));
  const kind = (f) => ({ ".webp": "webp", ".png": "png" })[path.extname(f)] ?? "jpeg";
  const art = Object.fromEntries(Object.entries(spec.art ?? {}).map(([n, f]) => [n, `data:image/${kind(f)};base64,${b64(f)}`]));
  await page.setContent(PAGE);
  // Fonts load only once text asks for them, so load them first: the layout fit measures text.
  await page.evaluate(() => Promise.all(["700 78px 'Sora Variable'", "400 60px 'Sora Variable'", "italic 400 80px 'Instrument Serif'",
    "400 80px 'Instrument Serif'"].map((f) => document.fonts.load(f))).then(() => document.fonts.ready));
  await page.evaluate((s) => window.build(s), { ...spec, icons, photos, art });
  await page.evaluate(() => Promise.all([...document.images].map((i) => i.decode().catch(() => null))));
  // MOSVIDEO_MOTION_STILL=end (or seconds): one still per scene as <out>.jpg, for a quick look.
  const n = Math.max(1, Math.ceil(spec.dur * fps));
  const busy = await page.evaluate(() => window.busy());
  // A frame on either side of a busy stretch is filmed too, so a blend never reaches into it.
  const moving = (t) => busy.some(([a, b]) => t >= a - 1.5 / fps && t <= b + 1.5 / fps);
  const calm = Array.from({ length: Math.max(0, n - CALM) }, (_, i) => i).filter((i) => !busy.some(([a, b]) => (i + CALM) / fps >= a && i / fps <= b));
  const still = process.env.MOSVIDEO_MOTION_STILL;
  if (still) {
    await page.evaluate((t) => window.render(t), still === "end" ? spec.dur : Number(still));
    await page.screenshot({ path: `${out}.jpg`, type: "jpeg", quality: 85 });
    const problems = await faults(page, spec, size, calm, fps, out.replace(/\.mp4$/, ""));
    const laid = [];
    if (process.env.MOSVIDEO_LAID && spec.template === "story") {
      for (let t = 0.5; t < spec.dur; t += 0.5) {
        await page.evaluate((x) => window.render(x), t);
        laid.push(...(await page.evaluate(LAID, t)));
      }
    }
    writeFileSync(`${out}.json`, JSON.stringify({ frames: 0, kept: [], problems, laid }));
    return problems;
  }
  const kept = [];
  for (let i = 0; i < n; i++) if (i === 0 || i === n - 1 || i % CALM === 0 || moving(i / fps)) kept.push(i);
  // Fine enough that soft light on a dark place shows no squares: the film is encoded from it
  // once more (aq-mode 3 gives dark parts their share of the bits, at the same size).
  const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-r", String(fps), "-i", "-",
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "11", "-x264-params", "aq-mode=3", "-pix_fmt", "yuv420p", out], { stdio: ["pipe", "inherit", "inherit"] });
  const done = new Promise((ok, bad) => ff.on("close", (c) => (c === 0 ? ok() : bad(new Error(`ffmpeg failed for ${out}`)))));
  for (const i of kept) {
    await page.evaluate((t) => window.render(t), i / fps);
    const jpg = await page.screenshot({ type: "jpeg", quality: 97 });
    if (!ff.stdin.write(jpg)) await new Promise((r) => ff.stdin.once("drain", r));
  }
  ff.stdin.end();
  await done;
  await page.evaluate((t) => window.render(t), spec.dur + 5);
  const problems = await faults(page, spec, size, calm, fps);
  writeFileSync(`${out}.json`, JSON.stringify({ frames: n, kept, problems }));
  return problems;
}

async function main() {
  const jobs = JSON.parse(readFileSync(process.argv[2], "utf8"));
  if (!jobs.length) return;
  const size = SIZES[jobs[0].spec.shape ?? "wide"];
  if (!size) throw new Error(`no film shape ${jobs[0].spec.shape}`);
  // A still is for looking at the layout: one device pixel per layout pixel is enough.
  const px = process.env.MOSVIDEO_MOTION_STILL ? 1 : (jobs[0].px ?? 1);
  const browser = await chromium.launch();
  // A frame spends most of its time waiting on the browser, so a few pages film at once.
  const workers = Math.max(1, Math.min(jobs.length, Number(process.env.MOSVIDEO_MOTION_PAGES ?? 3)));
  let next = 0;
  const worker = async () => {
    const page = await browser.newPage({ viewport: { width: size[0], height: size[1] }, deviceScaleFactor: px });
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    while (next < jobs.length) {
      const job = jobs[next++];
      const problems = await film(page, job, size);
      if (errors.length) throw new Error(`${job.out}: ${errors.join("; ")}`);
      for (const p of problems) console.error(`${path.basename(job.out)}: ${p}`);
    }
    await page.close();
  };
  try {
    await Promise.all(Array.from({ length: workers }, worker));
  } finally {
    await browser.close();
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});

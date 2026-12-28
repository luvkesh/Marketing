/**
 * Draws every piece of text the film puts on screen (title cards, scene captions, chapter
 * marks, card points) with Chromium, so each language is shaped properly (Devanagari, CJK)
 * and set in the app's own font. Writes PNGs (transparent where nothing is drawn) and
 * layout.json with where each card point sits. The film maker (render.py) only places them.
 *
 *   node overlays.mjs <spec.json> <out dir>
 *
 * spec: { lang, shape, px, view, radius, items: [{ key, kind: "title"|"end"|"card"|"caption"|
 *         "chapter"|"backdrop", ... }] }
 * shape is the film's shape ("wide" 1920 x 1080, "tall" 1080 x 1920, "square" 1080 x 1080) and
 * px its device pixels per layout pixel (2 for the 4K master); layout.json stays in layout
 * pixels. A narrow film's app scenes stand on the "backdrop" picture, in the slot `view`
 * ([x, y, w, h]) with corners of `radius`; its captions wrap, in a band of their own.
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { SORA as sora, esc, icon, logo, require } from "./art.mjs";

const { chromium } = require("@playwright/test");

const PILL_PAD = 60;
const SIZES = { wide: [1920, 1080], tall: [1080, 1920], square: [1080, 1080] };
// The band a title card's words keep to, top and foot (the tall film keeps clear of what
// social apps draw over a video's head and foot).
const BAND = { wide: [0, 1010], tall: [230, 1580], square: [50, 1030] };

// Colours: the AutoGrow X logo (forest green, gold) on the app's light page look.
const css = (W, H) => `
${sora ? `@font-face { font-family: "Sora Variable"; src: url(data:font/woff2;base64,${sora}) format("woff2"); font-weight: 100 800; }` : ""}
:root { --ink: #0b3b27; --green: #0b5a37; --gold: #e3aa3c; --soft: #4b5d55; }
* { box-sizing: border-box; margin: 0; }
html, body { width: ${W}px; height: ${H}px; background: transparent; }
body { font-family: "Sora Variable", "Noto Sans Devanagari", "Noto Sans CJK JP", "Noto Sans", sans-serif; color: var(--ink); -webkit-font-smoothing: antialiased; }
.stage { position: absolute; inset: 0; overflow: hidden;
  background: radial-gradient(1200px 800px at 12% 10%, #e9f7ee 0%, transparent 60%),
              radial-gradient(1000px 700px at 95% 95%, #fbf1dc 0%, transparent 60%),
              linear-gradient(160deg, #f7fbf8 0%, #f4f6f2 100%); }
.stage.points-only { background: transparent; }
.logo { position: absolute; left: 120px; top: 96px; height: 40px; }
.icon { position: absolute; width: 360px; height: 360px; right: 150px; top: 300px;
  filter: var(--smooth,) drop-shadow(0 28px 40px rgba(11, 90, 55, .18)); }
/* A 3D picture is 256 pixels wide and was cut out by hand: drawn larger than that, and
   larger again in a 4K master, its outline is a staircase. */
.icon.cutout { --smooth: url(#smooth); }
.stage.square .icon { --smooth: ; }
.kicker { position: absolute; left: 120px; top: 250px; font-size: 30px; font-weight: 600; color: var(--gold); letter-spacing: .02em; }
.title { position: absolute; left: 120px; top: 330px; width: 1150px; font-size: 92px; line-height: 1.08; font-weight: 700; letter-spacing: -.02em; color: var(--green); }
.card .title { top: 200px; font-size: 80px; }
.summary { position: absolute; left: 120px; width: 1100px; font-size: 38px; line-height: 1.4; color: var(--soft); font-weight: 400; }
.points { position: absolute; left: 120px; top: 380px; width: 1150px; display: flex; flex-direction: column; gap: 36px; }
.point { display: flex; align-items: center; gap: 28px; padding: 26px 36px; border-radius: 28px; width: fit-content; max-width: 1150px;
  background: rgba(255,255,255,.86); box-shadow: 0 6px 16px rgba(11,59,39,.10), inset 0 0 0 1.5px rgba(11,90,55,.10);
  font-size: 44px; line-height: 1.3; font-weight: 500; }
.dot { flex: none; width: 22px; height: 22px; border-radius: 50%; background: var(--gold); box-shadow: 0 0 0 7px rgba(227,170,60,.22); }
.stage.points-only .title, .stage.points-only .icon, .stage.points-only .logo { visibility: hidden; }
.stage:not(.points-only) .point { visibility: hidden; }
.pill { position: absolute; left: ${PILL_PAD}px; top: ${PILL_PAD}px; display: inline-flex; align-items: center; gap: 16px; white-space: nowrap;
  padding: 18px 30px; border-radius: 999px; background: rgba(255,255,255,.94);
  box-shadow: 0 10px 34px rgba(11,59,39,.16), inset 0 0 0 1.5px rgba(11,90,55,.12); font-size: 36px; font-weight: 600; }
.pill.chapter { font-size: 28px; padding: 14px 26px; color: var(--green); }
.pill .num { color: var(--gold); font-weight: 700; }
.pill .bar { width: 8px; height: 34px; border-radius: 4px; background: linear-gradient(var(--green), var(--gold)); }
.whole { white-space: nowrap; }
/* A title card that comes after a film's opening scenes: the title alone, large. */
.stage.brief .title { font-size: 118px; width: 1200px; text-wrap: balance; }
.stage.brief .kicker { font-size: 36px; top: 232px; }
.end .title { top: 380px; text-align: center; left: 200px; width: ${W - 400}px; font-size: 76px; text-wrap: balance; }
.end .logo { left: 50%; transform: translateX(-50%); top: 276px; height: 50px; }
/* A lesson of a course: where it stands on its title card, and what follows on its end card. */
.next { position: absolute; left: 200px; width: ${W - 400}px; text-align: center; font-size: 36px; line-height: 1.35; font-weight: 500; color: var(--soft); text-wrap: balance; }
.next b { color: var(--gold); font-weight: 700; margin-right: 14px; }

/* tall: 1080 x 1920. Words stay between 220 px from the top and 330 px from the bottom. */
.stage.tall .logo { left: 80px; top: 250px; height: 44px; }
.stage.tall .icon { width: 300px; height: 300px; left: 80px; right: auto; top: 380px; }
.stage.tall .title { left: 80px; top: 740px; width: 920px; font-size: 84px; }
.stage.tall.brief .title { font-size: 104px; width: 920px; }
.stage.tall.brief .kicker { font-size: 40px; top: 704px; }
.stage.tall .summary { left: 80px; width: 920px; font-size: 36px; }
.stage.tall.end .logo { left: 50%; top: 720px; height: 56px; }
.stage.tall.end .title { left: 90px; top: 820px; width: 900px; font-size: 64px; }
.stage.tall .kicker { left: 80px; top: 716px; font-size: 34px; }
.stage.tall.series .title { top: 784px; }
.stage.tall .next { left: 90px; width: 900px; font-size: 38px; }
/* square: 1080 x 1080 */
.stage.square .logo { left: 60px; top: 64px; height: 36px; }
.stage.square .icon { width: 170px; height: 170px; right: 60px; top: 50px; }
.stage.square .title { left: 60px; top: 250px; width: 960px; font-size: 62px; }
.stage.square.brief .title { font-size: 84px; width: 960px; }
.stage.square.brief .kicker { font-size: 32px; top: 184px; }
.stage.square .summary { left: 60px; width: 960px; font-size: 29px; }
.stage.square.end .logo { left: 50%; top: 360px; height: 46px; }
.stage.square.end .title { left: 90px; top: 450px; width: 900px; font-size: 52px; }
.stage.square .kicker { left: 60px; top: 190px; font-size: 27px; }
.stage.square .next { left: 90px; width: 900px; font-size: 31px; }
/* A narrow film's caption wraps instead of running off the frame. */
.pill.block { white-space: normal; display: inline-block; max-width: ${W - 120}px; text-align: center; border-radius: 30px;
  padding: 20px 34px; font-size: 40px; line-height: 1.3; text-wrap: balance; }
.pill.block.square { font-size: 34px; padding: 16px 28px; }
.pill.chapter.tall { font-size: 38px; padding: 18px 32px; }
.pill.chapter.square { font-size: 32px; padding: 16px 28px; }
/* What a narrow film's app scenes stand on: the motion scenes' dark green, and a slot whose
   shadow and edge stay around the picture put into it. */
.stage.dark { background: radial-gradient(1100px 760px at 8% 0%, #12452e 0%, transparent 65%),
  radial-gradient(900px 700px at 100% 100%, #2a2108 0%, transparent 60%), linear-gradient(155deg, #0a2a1c 0%, #04140d 70%); }
.slot { position: absolute; background: #0c1f17; box-shadow: 0 30px 80px rgba(0,0,0,.5), 0 0 0 2px rgba(255,255,255,.16); }
`;

// Draws the outline again from the picture's own shape, softened and made firm, with the
// colours beside the edge spread out to fill it.
const SMOOTH = `<svg width="0" height="0" style="position:absolute"><filter id="smooth" x="-5%" y="-5%" width="110%" height="110%" color-interpolation-filters="sRGB">
  <feMorphology in="SourceGraphic" operator="dilate" radius="1.5" result="spread"/>
  <feMerge result="full"><feMergeNode in="spread"/><feMergeNode in="SourceGraphic"/></feMerge>
  <feGaussianBlur in="SourceAlpha" stdDeviation="1.6"/>
  <feComponentTransfer result="outline"><feFuncA type="linear" slope="3.2" intercept="-1.25"/></feComponentTransfer>
  <feComposite in="full" in2="outline" operator="in"/></filter></svg>`;
/** Words of a title, escaped; one with a hyphen in it stays whole ("two-" at a line's end read
 * as a mistake). */
const whole = (text) => esc(text).replace(/[^\s-]+(?:-[^\s-]+)+/g, '<span class="whole">$&</span>');
// A channel's logo is a drawing with clean edges already.
const picture = (name) => `<img class="icon${name.startsWith("brand:") ? "" : " cutout"}" src="${icon(name)}">`;

function html(item, spec) {
  const shape = spec.shape ?? "wide";
  switch (item.kind) {
    case "title":
      return `<div class="stage ${shape}${item.kicker ? " series" : ""}${item.summary ? "" : " brief"}"><img class="logo" src="${logo()}">
        ${item.icon ? picture(item.icon) : ""}
        ${item.kicker ? `<div class="kicker">${esc(item.kicker)}</div>` : ""}
        <div class="title" id="t">${whole(item.title)}</div>
        ${item.summary ? `<div class="summary" id="s">${esc(item.summary)}</div>` : ""}</div>`;
    case "end":
      return `<div class="stage end ${shape}"><img class="logo" src="${logo()}"><div class="title" id="t">${whole(item.title)}</div>
        ${item.next ? `<div class="next" id="n"><b>${esc(item.next.label)}</b>${whole(item.next.title)}</div>` : ""}</div>`;
    case "card":
      return `<div class="stage card" id="stage">
        ${item.icon ? picture(item.icon) : ""}
        <div class="title">${whole(item.title)}</div>
        <div class="points">${item.points.map((p, i) => `<div class="point" id="p${i}"><span class="dot"></span>${esc(p)}</div>`).join("")}</div></div>`;
    case "caption":
      return `<div class="pill${shape === "wide" ? "" : ` block ${shape}`}" id="pill">${esc(item.text)}</div>`;
    case "chapter":
      return `<div class="pill chapter ${shape}" id="pill"><span class="num">${esc(item.number)}</span>${esc(item.text)}</div>`;
    case "backdrop": {
      const [x, y, w, h] = spec.view;
      return `<div class="stage dark"><div class="slot" style="left:${x}px;top:${y}px;width:${w}px;height:${h}px;border-radius:${spec.radius ?? 0}px"></div></div>`;
    }
    default:
      throw new Error(`unknown overlay ${item.kind}`);
  }
}

/** Moves a card's parts together to the middle of its frame (in the tall film, of
 * the part the apps leave free): as much space above the first as below the last. Beside the
 * words, as in the wide film, the picture stands in the middle by itself. */
async function balance(page, [top, foot], aside) {
  await page.evaluate(([a, b, alone]) => {
    const parts = [...document.querySelectorAll(".stage > *")];
    for (const group of alone ? [parts.filter((e) => e.matches(".icon")), parts.filter((e) => !e.matches(".icon"))] : [parts]) {
      const boxes = group.map((e) => e.getBoundingClientRect());
      const shift = Math.round((a + b - Math.min(...boxes.map((r) => r.top)) - Math.max(...boxes.map((r) => r.bottom))) / 2);
      for (const e of group) e.style.top = `${parseFloat(getComputedStyle(e).top) + shift}px`;
    }
  }, [top, foot, aside]);
}

async function main() {
  const [specPath, outDir] = process.argv.slice(2);
  const spec = JSON.parse(readFileSync(specPath, "utf8"));
  mkdirSync(outDir, { recursive: true });
  const shape = spec.shape ?? "wide";
  if (!SIZES[shape]) throw new Error(`no film shape ${shape}`);
  const [W, H] = SIZES[shape];
  const CSS = css(W, H);
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: spec.px ?? 1 })).newPage();
  const layout = {};
  const problems = [];
  for (const item of spec.items) {
    await page.setContent(`<!doctype html><html lang="${spec.lang}"><meta charset="utf-8"><style>${CSS}</style><body>${SMOOTH}${html(item, spec)}</body></html>`);
    await page.evaluate(() => document.fonts.ready);
    await page.waitForFunction(() => [...document.images].every((i) => i.complete));
    const file = (suffix = "") => path.join(outDir, `${item.key}${suffix}.png`);
    if (item.kind === "title") {
      // Place the summary under however many lines the title took; a long title gets smaller
      // until the summary ends above the band's foot.
      const problem = await page.evaluate(([, foot]) => {
        const t = document.getElementById("t"), s = document.getElementById("s");
        let fs = parseFloat(getComputedStyle(t).fontSize);
        // A card without a summary only has to hold its title.
        if (!s) {
          while (t.getBoundingClientRect().bottom > foot && fs > 44) { fs -= 4; t.style.fontSize = `${fs}px`; }
          return null;
        }
        const place = () => { s.style.top = `${t.getBoundingClientRect().bottom + 36}px`; return s.getBoundingClientRect().bottom; };
        while (place() > foot && fs > 44) { fs -= 4; t.style.fontSize = `${fs}px`; }
        // Then the summary gets a little smaller; one still too long is for the writer to cut.
        let ss = parseFloat(getComputedStyle(s).fontSize);
        const least = ss * 0.8;
        while (place() > foot && ss > least) { ss -= 1; s.style.fontSize = `${ss}px`; }
        if (place() > foot) return "the title card's summary runs off the frame: shorten the summary";
        return null;
      }, BAND[shape]);
      if (problem) problems.push(problem);
    }
    if (item.kind === "end" && item.next) {
      // What follows stands under however many lines the title took, inside the band.
      const problem = await page.evaluate(([, foot]) => {
        const n = document.getElementById("n");
        n.style.top = `${document.getElementById("t").getBoundingClientRect().bottom + 44}px`;
        return n.getBoundingClientRect().bottom > foot ? "the end card's next lesson runs off the frame" : null;
      }, BAND[shape]);
      if (problem) problems.push(problem);
    }
    if (["title", "end", "card"].includes(item.kind)) await balance(page, shape === "tall" ? BAND.tall : [0, H], shape === "wide");
    if (item.kind === "caption" || item.kind === "chapter") {
      // The picture takes in the pill's whole shadow (0 10px 34px reaches 44 px below and
      // 34 px to the sides): cut at the pill's own edge, the shadow ended in a hard line
      // (owner, 2026-12-20: "the shadow on the labels are broken ... sharply cut").
      const b = await page.locator("#pill").boundingBox();
      const clip = { x: b.x - PILL_PAD, y: b.y - PILL_PAD, width: b.width + 2 * PILL_PAD, height: b.height + 2 * PILL_PAD };
      await page.screenshot({ path: file(), omitBackground: true, clip });
      layout[item.key] = { w: Math.round(b.width), h: Math.round(b.height), pad: PILL_PAD };
      continue;
    }
    await page.screenshot({ path: file(), omitBackground: false });
    if (item.kind === "card") {
      await page.evaluate(() => document.getElementById("stage").classList.add("points-only"));
      await page.screenshot({ path: file("-points"), omitBackground: true });
      layout[item.key] = {
        points: await page.$$eval(".point", (els) =>
          els.map((e) => {
            const r = e.getBoundingClientRect();
            // Each point's slice holds its shadow (0 6px 16px: 10 px above, 22 px below,
            // 16 px to the sides) and stops halfway into the 36 px gap to the next point.
            return [Math.floor(r.x) - 18, Math.floor(r.y) - 12, Math.ceil(r.width) + 36, Math.ceil(r.height) + 36];
          }),
        ),
      };
    }
  }
  // What does not fit, for the build to refuse (never a key of an item: those are their own).
  layout.problems = problems;
  writeFileSync(path.join(outDir, "layout.json"), JSON.stringify(layout));
  await browser.close();
}

main().catch((err) => {
  console.error(err.stack ?? String(err));
  process.exit(1);
});

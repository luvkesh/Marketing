/**
 * Draws every piece of text the film puts on screen (title cards, scene captions, chapter
 * marks, card points) with Chromium, so each language is shaped properly (Devanagari, CJK)
 * and set in the app's own font. Writes PNGs (transparent where nothing is drawn) and
 * layout.json with where each card point sits. The film maker (render.py) only places them.
 *
 *   node overlays.mjs <spec.json> <out dir>
 *
 * spec: { lang, items: [{ key, kind: "title"|"end"|"card"|"caption"|"chapter", ... }] }
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "../..");
const require = createRequire(path.join(ROOT, "apps/web/package.json"));
const { chromium } = require("@playwright/test");

const PILL_PAD = 60;
const W = 1920;
const H = 1080;

const b64 = (file) => readFileSync(file).toString("base64");
const sora = (() => {
  try {
    return b64(require.resolve("@fontsource-variable/sora/files/sora-latin-wght-normal.woff2"));
  } catch {
    return null;
  }
})();
// An icon is one of the app's 3D pictures, or brand:<key>: the channel's official logo from
// apps/web/lib/channel-brands.ts, drawn the way ChannelLogo draws it (owner, 2026-12-21: "why
// are we not using the official WhatsApp logo everywhere where it's relevant").
const { CHANNEL_BRANDS, INSTAGRAM_GRADIENT } = await import(pathToFileURL(path.join(ROOT, "apps/web/lib/channel-brands.ts")).href);
function brandSvg(key) {
  const b = CHANNEL_BRANDS[key];
  if (!b) throw new Error(`no channel logo ${key} in apps/web/lib/channel-brands.ts`);
  const gradient = key === "instagram";
  const stops = INSTAGRAM_GRADIENT.map((c, i) => `<stop offset="${i / (INSTAGRAM_GRADIENT.length - 1)}" stop-color="${c}"/>`).join("");
  const parts = [
    gradient ? `<defs><linearGradient id="g" x1="0" y1="1" x2="1" y2="0">${stops}</linearGradient></defs>` : "",
    b.disc ? `<circle cx="12" cy="12" r="10.4" fill="${b.disc}"/>` : "",
    b.under ? `<path d="${b.under}" fill="${b.color}"/>` : "",
    b.layers ? `<g transform="scale(0.5)">${b.layers.map((l) => `<path d="${l.d}" fill="${l.fill}"/>`).join("")}</g>` : `<path d="${b.path}" fill="${b.fill ?? (gradient ? "url(#g)" : b.color)}"/>`,
    b.over ? `<path d="${b.over}" fill="#ffffff"/>` : "",
  ];
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">${parts.join("")}</svg>`;
}
const icon = (name) =>
  name.startsWith("brand:")
    ? `data:image/svg+xml;base64,${Buffer.from(brandSvg(name.slice(6))).toString("base64")}`
    : `data:image/webp;base64,${b64(path.join(ROOT, "apps/web/public/art/icons", `${name}.webp`))}`;
const logo = () => `data:image/svg+xml;base64,${b64(path.join(HERE, "assets/autogrowx-logo.svg"))}`;
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// Colours: the AutoGrow X logo (forest green, gold) on the app's light page look.
const CSS = `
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
  filter: drop-shadow(0 28px 40px rgba(11, 90, 55, .18)); }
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
.end .title { top: 380px; text-align: center; left: 0; width: ${W}px; font-size: 76px; }
.end .logo { left: 50%; transform: translateX(-50%); top: 300px; height: 50px; }
`;

function html(item) {
  switch (item.kind) {
    case "title":
      return `<div class="stage"><img class="logo" src="${logo()}">
        ${item.icon ? `<img class="icon" src="${icon(item.icon)}">` : ""}
        <div class="title" id="t">${esc(item.title)}</div>
        <div class="summary" id="s">${esc(item.summary)}</div></div>`;
    case "end":
      return `<div class="stage end"><img class="logo" src="${logo()}"><div class="title">${esc(item.title)}</div></div>`;
    case "card":
      return `<div class="stage card" id="stage">
        ${item.icon ? `<img class="icon" src="${icon(item.icon)}">` : ""}
        <div class="title">${esc(item.title)}</div>
        <div class="points">${item.points.map((p, i) => `<div class="point" id="p${i}"><span class="dot"></span>${esc(p)}</div>`).join("")}</div></div>`;
    case "caption":
      return `<div class="pill" id="pill">${esc(item.text)}</div>`;
    case "chapter":
      return `<div class="pill chapter" id="pill"><span class="num">${esc(item.number)}</span>${esc(item.text)}</div>`;
    default:
      throw new Error(`unknown overlay ${item.kind}`);
  }
}

async function main() {
  const [specPath, outDir] = process.argv.slice(2);
  const spec = JSON.parse(readFileSync(specPath, "utf8"));
  mkdirSync(outDir, { recursive: true });
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 })).newPage();
  const layout = {};
  for (const item of spec.items) {
    await page.setContent(`<!doctype html><html lang="${spec.lang}"><meta charset="utf-8"><style>${CSS}</style><body>${html(item)}</body></html>`);
    await page.evaluate(() => document.fonts.ready);
    await page.waitForFunction(() => [...document.images].every((i) => i.complete));
    const file = (suffix = "") => path.join(outDir, `${item.key}${suffix}.png`);
    if (item.kind === "title") {
      // Place the summary under however many lines the title took.
      await page.evaluate(() => {
        const t = document.getElementById("t").getBoundingClientRect();
        document.getElementById("s").style.top = `${t.bottom + 36}px`;
      });
    }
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
  writeFileSync(path.join(outDir, "layout.json"), JSON.stringify(layout));
  await browser.close();
}

main().catch((err) => {
  console.error(err.stack ?? String(err));
  process.exit(1);
});

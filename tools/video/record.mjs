/**
 * Records the app for one video script (FORMAT.md): makes the fixture's business in the
 * running stack, then performs every scene's steps with Playwright and photographs the
 * window after each one. Writes <out>/rec.json and the pictures; draws nothing.
 *
 *   node record.mjs <script.json> <out dir> [--web http://localhost:3000] [--dsf 2]
 *
 * Playwright comes from apps/web (the same version the e2e tests use).
 */
import { spawnSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "../..");
const require = createRequire(path.join(ROOT, "apps/web/package.json"));
const { chromium } = require("@playwright/test");

export const VIEWPORT = { width: 1600, height: 900 };
/** Where customers open the app (stack.sh gives payment links the same address). */
const LIVE = "https://marketing.aertrip.com";
// Device pixels per window pixel: 2 fills the 1080p film even when zoomed in; the build asks
// for 3 (--dsf 3) when it makes a 4K master.
const DSF = 2;
const MAX_TYPING_SHOTS = 6;

function arg(name, fallback) {
  const i = process.argv.indexOf(name);
  return i > 0 ? process.argv[i + 1] : fallback;
}

/** A Playwright locator from a FORMAT.md target. */
function locate(page, t) {
  let loc;
  if (t.role) loc = page.getByRole(t.role, t.name ? { name: t.name, exact: !!t.exact } : {});
  else if (t.label) loc = page.getByLabel(t.label, { exact: !!t.exact });
  else if (t.text) loc = page.getByText(t.text, { exact: !!t.exact });
  else if (t.testid) loc = page.getByTestId(t.testid);
  else loc = page.locator(t.css);
  return loc.nth(t.nth ?? 0);
}

async function settle(page) {
  await page.waitForLoadState("networkidle", { timeout: 8_000 }).catch(() => {});
  await page
    .evaluate(() =>
      Promise.race([
        Promise.all(document.getAnimations().map((a) => a.finished.catch(() => {}))),
        new Promise((r) => setTimeout(r, 2_000)),
      ]),
    )
    .catch(() => {});
  await page.evaluate(() => document.fonts?.ready).catch(() => {});
  await page.waitForTimeout(250);
}

/** A link the app shows starts with this stack's own address (http://localhost:3000): the film
 * shows the live app's, as a customer sees it. Only what is on screen changes, never a field a
 * person types in. */
async function showLiveAddress(page) {
  await page
    .evaluate((live) => {
      const here = /https?:\/\/localhost:300[01](?!\d)/g;
      for (const el of document.querySelectorAll("input[readonly], textarea[readonly]")) {
        if (el.value.search(here) >= 0) el.value = el.value.replace(here, live);
      }
      const texts = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (texts.nextNode()) {
        const n = texts.currentNode;
        if (n.data.search(here) >= 0) n.data = n.data.replace(here, live);
      }
    }, LIVE)
    .catch(() => {});
}

/** The pointer rests where the last press left it. When a panel opens under it, the browser
 * marks what is there now as pointed at only sometimes, so the same step gave two pictures.
 * A tiny move there and back makes it look every time. */
async function restPointer(page) {
  if (!page.__at) return;
  const [x, y] = page.__at;
  await page.mouse.move(x + 1, y);
  await page.mouse.move(x, y);
}

/** The colour of the practice business's square. The app picks it from the business's id
 * (apps/web/lib/business-mark.ts), which is new in every recording: the square would change
 * colour from film to film, and every film would be drawn again whenever the app changes. */
const MARK_HUE = "5";

async function sameMark(page) {
  await page
    .evaluate((hue) => {
      for (const el of document.querySelectorAll(".mos-business-mark[data-hue]")) el.dataset.hue = hue;
    }, MARK_HUE)
    .catch(() => {});
}

/** What a viewer would call a bug on the screen as it is now (owner, 2026-12-21: "Each video
 * should be bug-free"): broken pictures, error pages, placeholder words such as undefined or
 * NaN, and labels cut off by their own box. Each one stops the build. */
export async function looksBroken(page) {
  return page
    .evaluate(() => {
      const out = [];
      const vw = innerWidth, vh = innerHeight;
      const onScreen = (el) => {
        const r = el.getBoundingClientRect();
        const css = getComputedStyle(el);
        return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < vh && r.right > 0 && r.left < vw
          && css.visibility !== "hidden" && css.opacity !== "0";
      };
      const name = (el) => (el.getAttribute("aria-label") || el.textContent || el.getAttribute("alt") || el.tagName).trim().slice(0, 60);
      for (const img of document.images) {
        if (onScreen(img) && img.complete && img.naturalWidth === 0) out.push(`broken picture: ${img.getAttribute("src")?.slice(0, 80)}`);
      }
      const text = document.body.innerText;
      for (const bad of ["undefined", "NaN", "[object Object]", "Invalid Date", "Application error", "Something went wrong", "This page could not be found", "Internal Server Error", "Unhandled Runtime Error"]) {
        const re = new RegExp(`(^|[^\\w])${bad.replace(/[[\]]/g, "\\$&")}([^\\w]|$)`);
        if (re.test(text)) out.push(`the screen says "${bad}"`);
      }
      if (document.querySelector("nextjs-portal")) out.push("the Next.js error overlay is open");
      // A label, button or heading whose words run past its own box and are cut, with no "...".
      for (const el of document.querySelectorAll("button, a, label, h1, h2, h3, h4, th, [role=tab], [class*=badge], [class*=chip], [class*=pill]")) {
        if (!onScreen(el) || !el.textContent?.trim()) continue;
        const css = getComputedStyle(el);
        const clips = ["hidden", "clip"].includes(css.overflowX) || ["hidden", "clip"].includes(css.overflow);
        if (!clips || css.textOverflow === "ellipsis") continue;
        // Words only for screen readers (sr-only: a 1 px box) are meant to be hidden.
        if (el.offsetWidth <= 2 || el.offsetHeight <= 2 || css.clip !== "auto" || css.clipPath !== "none") continue;
        // The words' own painted box against the element's: cut when they run past its edge.
        // A part inside it that ends in "..." by itself (a currency's long name) is not cut.
        const shortens = (part) => {
          for (let p = part; p && p !== el; p = p.parentElement) if (getComputedStyle(p).textOverflow === "ellipsis") return true;
          return false;
        };
        const r = el.getBoundingClientRect();
        const cut = (w) => w.width > 0 && (w.right > r.right + 1 || w.left < r.left - 1 || w.bottom > r.bottom + 2);
        const range = document.createRange();
        const texts = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        let some = false;
        while (!some && texts.nextNode()) {
          if (!texts.currentNode.data.trim() || shortens(texts.currentNode.parentElement)) continue;
          range.selectNodeContents(texts.currentNode);
          some = cut(range.getBoundingClientRect());
        }
        if (some)
          out.push(`cut-off words: "${name(el)}"`);
      }
      return out;
    })
    .catch((err) => [`could not check the screen: ${err.message}`]);
}

/**
 * The dates and times the page shows, which differ in every recording: where each one stands,
 * to the end of its line (a longer time moves the words after it), and the words around it.
 * The fingerprint (mosvideo/build.py) leaves those places out of the pictures and keeps the
 * words, so a film is not drawn again because a clock moved on. The code at the end of a
 * short link (…/l/MZR99ZHT) is made at random, so it counts as one of them, also where the page
 * shows it by itself.
 */
export async function clocksOf(page) {
  return page
    .evaluate(() => {
      const month = "(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)[a-z]*";
      const links = [...document.querySelectorAll("input[readonly], textarea[readonly]")];
      const codes = [document.body.innerText, ...links.map((el) => el.value)]
        .flatMap((says) => [...says.matchAll(/\/l\/([A-Z2-9]{8})\b/g)]) // mos/paylinks/service.py, new_code
        .map((m) => m[1]);
      const time = "\\d{1,2}:\\d{2}(?::\\d{2})?(?:\\s?[ap]\\.?m\\.?)?";
      const when = new RegExp(
        `\\b\\d{1,2} ${month}(?: \\d{4})?(?:,? ${time})?|\\b${time}|\\b\\d+ (?:second|minute|hour|day|week)s? ago\\b|\\bjust now\\b${[...new Set(codes)].map((c) => `|\\b${c}\\b`).join("")}`,
        "gi",
      );
      const out = [];
      const add = (r, right, words) => {
        if (r.width <= 0 || r.height <= 0 || r.bottom <= 0 || r.top >= innerHeight || r.left >= innerWidth || right <= 0) return;
        out.push({ box: [r.left, r.top, Math.max(r.right, right) - r.left, r.height].map(Math.round), words });
      };
      const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let node = walk.nextNode(); node; node = walk.nextNode()) {
        const found = [...node.data.matchAll(when)];
        if (!found.length) continue;
        // The line ends with the block the text is in, or with the row of things beside it.
        let block = node.parentElement;
        const beside = (el) => /flex|grid/.test(getComputedStyle(el.parentElement ?? el).display);
        while (block.parentElement && (/^inline|contents/.test(getComputedStyle(block).display) || beside(block))) block = block.parentElement;
        const right = block.getBoundingClientRect().right;
        // What the rest of that line says is left out of the picture too, so its words count.
        const said = block.innerText.length <= 400 ? block.innerText : node.data;
        const words = said.replace(when, "#").replace(/\s+/g, " ").trim();
        for (const m of found) {
          const range = document.createRange();
          range.setStart(node, m.index);
          range.setEnd(node, m.index + m[0].length);
          for (const r of range.getClientRects()) add(r, right, words);
        }
      }
      for (const el of document.querySelectorAll("input[type=date], input[type=time], input[type=datetime-local]")) {
        const r = el.getBoundingClientRect();
        add(r, r.right, `field ${el.type}`);
      }
      for (const el of links) {
        if (!codes.some((c) => el.value.includes(c))) continue;
        const r = el.getBoundingClientRect();
        add(r, r.right, el.value.replace(when, "#"));
      }
      return out;
    })
    .catch(() => []);
}

/** The part of a target with something in it to read: its words and pictures, or what a field
 * says. A heading, a row or a field is often as wide as the page while its words end early, and
 * the close camera of a phone film must not stand in the empty rest. Null when it has none. */
async function wordsOf(loc, timeout = 20_000) {
  return loc.evaluate((el, [vw, vh]) => {
    const own = el.getBoundingClientRect();
    const cut = (l, t, r, b) => {
      const x1 = Math.max(0, own.left, l), y1 = Math.max(0, own.top, t);
      const x2 = Math.min(vw, own.right, r), y2 = Math.min(vh, own.bottom, b);
      return x2 > x1 && y2 > y1 ? [x1, y1, x2 - x1, y2 - y1] : null;
    };
    if (el.matches("input, select, textarea")) {
      const css = getComputedStyle(el);
      const pen = document.createElement("canvas").getContext("2d");
      // Piece by piece: the short form reads empty here, and the pen would keep its tiny default.
      pen.font = `${css.fontStyle} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`;
      const says = el.matches("select") ? (el.selectedOptions[0]?.textContent ?? "") : el.value || el.placeholder || "";
      const wide = Math.max(0, ...says.split("\n").map((line) => pen.measureText(line).width));
      // At least the start of the field, so an empty one is seen for what it is.
      return cut(own.left, own.top, own.left + Math.max(240, parseFloat(css.paddingLeft) + wide + 24), own.bottom);
    }
    const rects = [];
    const texts = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = texts.nextNode(); n; n = texts.nextNode()) {
      if (!n.textContent.trim() || getComputedStyle(n.parentElement).visibility === "hidden") continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      rects.push(...range.getClientRects());
    }
    for (const e of el.querySelectorAll("img, svg, video, canvas, button")) rects.push(e.getBoundingClientRect());
    const seen = rects.filter((r) => r.width > 2 && r.height > 2 && r.bottom > own.top && r.top < own.bottom && r.right > own.left && r.left < own.right);
    if (!seen.length) return null;
    return cut(Math.min(...seen.map((r) => r.left)), Math.min(...seen.map((r) => r.top)), Math.max(...seen.map((r) => r.right)), Math.max(...seen.map((r) => r.bottom)));
  }, [VIEWPORT.width, VIEWPORT.height], { timeout });
}

async function box(loc) {
  await loc.waitFor({ state: "visible", timeout: 20_000 });
  const before = await loc.page().evaluate(() => [scrollX, scrollY]);
  await loc.scrollIntoViewIfNeeded();
  const after = await loc.page().evaluate(() => [scrollX, scrollY]);
  const b = await loc.boundingBox();
  if (!b) throw new Error("the target has no box on screen");
  // What the viewer needs to see with the target: the target, its label, and the heading of
  // the small section it sits in. A zoom frames all of it, so it never cuts the words that
  // say what the target is (owner, 2026-12-21: zooms "at the centre" cut the main labels).
  const frame = await loc.evaluate((el, [vw, vh]) => {
    const rects = [el.getBoundingClientRect()];
    const labels = el.labels ? [...el.labels] : [];
    for (const id of (el.getAttribute("aria-labelledby") ?? "").split(/\s+/).filter(Boolean)) {
      const l = document.getElementById(id);
      if (l) labels.push(l);
    }
    for (const l of labels) rects.push(l.getBoundingClientRect());
    // The card the target sits in, when it is small enough to show whole: a zoom on a line
    // of text shows the card around it, edges and all, not a slice of the page.
    for (let up = el.parentElement; up && up !== document.body; up = up.parentElement) {
      const r = up.getBoundingClientRect();
      if (r.width > vw * 0.8 || r.height > vh * 0.6) break;
      const css = getComputedStyle(up);
      const boxed = parseFloat(css.borderTopLeftRadius) > 0 && (css.boxShadow !== "none" || css.backgroundColor !== "rgba(0, 0, 0, 0)" || css.backgroundImage !== "none");
      if (boxed) {
        rects.push(r);
        break;
      }
    }
    const section = el.parentElement?.closest("fieldset, section, article, form, dialog, [role=region], [role=dialog], li, .mos-card, .mos-tile");
    if (section) {
      const s = section.getBoundingClientRect();
      const head = section.querySelector("legend, h1, h2, h3, h4, [role=heading]");
      if (head && s.height < vh * 0.7 && s.width < vw * 0.9) rects.push(head.getBoundingClientRect());
    }
    const seen = rects.filter((r) => r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < vh && r.right > 0 && r.left < vw);
    const x1 = Math.max(0, Math.min(...seen.map((r) => r.left)));
    const y1 = Math.max(0, Math.min(...seen.map((r) => r.top)));
    const x2 = Math.min(vw, Math.max(...seen.map((r) => r.right)));
    const y2 = Math.min(vh, Math.max(...seen.map((r) => r.bottom)));
    return [x1, y1, x2 - x1, y2 - y1];
  }, [VIEWPORT.width, VIEWPORT.height]);
  return {
    rect: [b.x, b.y, b.width, b.height],
    frame,
    words: await wordsOf(loc),
    scrolled: before[0] !== after[0] || before[1] !== after[1],
  };
}

/** Dates in typed text, in India time, so a rebuild months later still types sensible days:
 * {date:+30} / {date:-7} (days from today), {month-start}, {month-end}, as YYYY-MM-DD. */
export function expandDates(text, now = new Date()) {
  const ist = (d) => new Date(d.getTime() + 330 * 60_000);
  const fmt = (d) => d.toISOString().slice(0, 10);
  const today = ist(now);
  return text
    .replace(/\{date:([+-]\d+)\}/g, (_, n) => fmt(new Date(today.getTime() + Number(n) * 86_400_000)))
    .replace(/\{month-start\}/g, () => fmt(new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1))))
    .replace(/\{month-end\}/g, () => fmt(new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + 1, 0))));
}

/** The newest code the app sent to a phone number in a local or CI run: the app writes
 * "<number> <code>" lines to MOS_SECOND_STEP_LOCAL_CODE_FILE (stack.sh sets it). */
export function codeFor(
  number,
  file = process.env.MOS_SECOND_STEP_LOCAL_CODE_FILE ?? path.join(HERE, "work/logs/second-step-codes.txt"),
) {
  let lines = [];
  try {
    lines = readFileSync(file, "utf8").split("\n");
  } catch {
    return null;
  }
  for (const line of lines.reverse()) {
    const [n, code] = line.trim().split(/\s+/);
    if (n === number && code) return code;
  }
  return null;
}

/** Typed text with its placeholders filled: dates, and {code:+919876543210} (the code just
 * sent to that number, waited for up to 5 s). */
async function expandText(text) {
  let out = expandDates(text);
  for (const m of [...out.matchAll(/\{code:(\+?\d+)\}/g)]) {
    let code = null;
    for (let i = 0; i < 25 && !code; i++) {
      code = codeFor(m[1]);
      if (!code) await new Promise((r) => setTimeout(r, 200));
    }
    if (!code) throw new Error(`no code was sent to ${m[1]} within 5 s`);
    out = out.replace(m[0], code);
  }
  return out;
}

function route(base, r) {
  if (r.startsWith("//")) return r.slice(1);
  return `${base}${r.startsWith("/") ? r : `/${r}`}`;
}

/** Runs apps/api/tests/e2e_<name>.py as a module (python -m tests.e2e_<name>), like the e2e specs. */
function runPy(script, args, env = {}) {
  const mod = script.replace(/\.py$/, "").replaceAll("/", ".");
  const res = spawnSync("uv", ["run", "python", "-m", mod, ...args], {
    cwd: path.join(ROOT, "apps/api"),
    env: { ...process.env, ...env },
    encoding: "utf8",
  });
  if (res.status !== 0) throw new Error(`${script} failed:\n${res.stdout}\n${res.stderr}`);
  return res.stdout.trim();
}

async function main() {
  const [scriptPath, outDir] = process.argv.slice(2);
  const web = arg("--web", "http://localhost:3000");
  const dsf = Number(arg("--dsf", DSF));
  if (![1, 2, 3].includes(dsf)) throw new Error(`--dsf ${dsf}: 1, 2 or 3`);
  const script = JSON.parse(readFileSync(scriptPath, "utf8"));
  mkdirSync(outDir, { recursive: true });

  const browser = await chromium.launch({ args: ["--hide-scrollbars", "--force-color-profile=srgb"] });
  const newPage = async () => {
    const context = await browser.newContext({
      baseURL: web,
      viewport: VIEWPORT,
      deviceScaleFactor: dsf,
      locale: "en-IN",
      colorScheme: "light",
      reducedMotion: "no-preference",
    });
    const page = await context.newPage();
    // Errors while a scene is filmed: the page's own, and the app's server failures.
    page.on("pageerror", (err) => page.__glitches?.push(`page error: ${err.message.split("\n")[0]}`));
    page.on("response", (res) => {
      const u = new URL(res.url());
      if (res.status() >= 500 && ["localhost", "127.0.0.1"].includes(u.hostname))
        page.__glitches?.push(`server answered ${res.status()} for ${u.pathname}`);
    });
    return page;
  };
  const owner = await newPage();
  const people = { owner };
  const ctx = {
    browser,
    page: owner,
    web,
    root: ROOT,
    fixtures: path.join(HERE, "fixtures"),
    py: (s, ...a) => runPy(s, a),
    /** A second signed-in person (dev sign-in); the fixture invites them if they must join. */
    as: async (email) => {
      if (people[email]) return people[email];
      const p = await newPage();
      // Straight to sign-in: a local or CI stack sends /auth/login on to the dev sign-in (the
      // landing page's "Sign in" opens a pop-up instead).
      await p.goto("/auth/login");
      await p.getByLabel("Email", { exact: true }).fill(email);
      await p.getByRole("button", { name: "Sign in" }).click();
      await p.waitForURL((u) => !u.pathname.startsWith("/sign-in"));
      people[email] = p;
      return p;
    },
  };

  // The practice ad, email, WhatsApp and social accounts keep what earlier films did there.
  ctx.py("tests/e2e_fresh_twins.py");

  let base = "";
  const ids = { org: "", brand: "" };
  if (script.fixture !== "none") {
    const mod = await import(pathToFileURL(path.join(HERE, "fixtures", `${script.fixture}.mjs`)).href);
    const made = await mod.fixture(ctx);
    base = `/o/${made.org}/b/${made.brand}`;
    Object.assign(ids, made);
    ctx.base = base;
  }

  // A video that signs up on screen (fixture "none") learns its business from the address.
  const learnBase = (page) => {
    if (base) return;
    const m = new URL(page.url()).pathname.match(/^\/o\/([^/]+)\/b\/([^/]+)(\/|$)/);
    if (m) {
      Object.assign(ids, { org: m[1], brand: m[2] });
      base = `/o/${m[1]}/b/${m[2]}`;
      ctx.base = base;
    }
  };

  let shotCount = 0;
  const glitches = [];
  const clocks = {};
  let filming = "";
  const shoot = async (page) => {
    await restPointer(page);
    await settle(page);
    await showLiveAddress(page);
    await sameMark(page);
    const file = `s${String(++shotCount).padStart(4, "0")}.png`;
    await page.screenshot({ path: path.join(outDir, file), animations: "disabled", caret: "hide" });
    const dated = await clocksOf(page);
    if (dated.length) clocks[file] = dated;
    const seen = [...(page.__glitches ?? []), ...(await looksBroken(page))];
    page.__glitches = [];
    for (const what of new Set(seen)) glitches.push({ scene: filming, shot: file, what });
    return file;
  };

  async function perform(page, step, ev, record) {
    const t = step.target ? locate(page, step.target) : null;
    if (t && step.do !== "wait") {
      const b = await box(t);
      ev.box = b.rect;
      ev.frame = b.frame;
      if (b.words) ev.words = b.words;
      if (b.scrolled && record) ev.before = await shoot(page);
      const [x, y, w, h] = b.rect;
      if (["click", "hover", "type"].includes(step.do)) page.__at = [x + w / 2, y + h / 2];
    }
    switch (step.do) {
      case "goto":
        await page.goto(route(base, step.route));
        break;
      case "click": {
        const was = page.url();
        await t.click();
        // A click can move to another page a moment later (a server action, then the client
        // router), after the network has gone quiet. Give it a moment, so the picture and the
        // next step's target are taken from the new page, not a blank or the old one.
        await page.waitForURL((u) => u.toString() !== was, { timeout: 1_500 }).catch(() => {});
        if (page.url() !== was) await page.waitForLoadState("domcontentloaded").catch(() => {});
        break;
      }
      case "hover":
        await t.hover();
        break;
      case "type": {
        await t.click();
        const text = ev.text ?? (await expandText(step.text));
        // Date and time fields take keys in the browser locale's order (DD/MM/YYYY in
        // en-IN), so typing ISO dates garbles them: fill those whole.
        const picker = await t.evaluate(
          (el) => el instanceof HTMLInputElement && ["date", "time", "datetime-local", "month", "week"].includes(el.type),
        );
        if (picker) {
          await t.fill(text);
          ev.typing = [];
          break;
        }
        await t.fill("");
        const n = record ? Math.min(MAX_TYPING_SHOTS, Math.max(1, Math.ceil(text.length / 4))) : 1;
        ev.typing = [];
        for (let i = 1; i <= n; i++) {
          const upto = Math.round((text.length * i) / n);
          await t.pressSequentially(text.slice(Math.round((text.length * (i - 1)) / n), upto));
          if (record && i < n) ev.typing.push({ chars: upto, file: await shoot(page) });
        }
        // What the field says now that it is filled in is what the viewer follows.
        ev.words = (await wordsOf(t, 1_000).catch(() => null)) ?? ev.words;
        break;
      }
      case "select":
        {
          // Exact label first, then the value, then the first option whose text holds it
          // (options with dates in them change from build to build).
          const want = expandDates(step.option);
          const label = await t.evaluate(
            (el, w) => [...el.options].map((o) => o.label).find((l) => l === w) ?? [...el.options].find((o) => o.value === w)?.label ?? [...el.options].map((o) => o.label).find((l) => l.includes(w)),
            want,
          );
          if (label === undefined) throw new Error(`no option like "${want}"`);
          await t.selectOption({ label });
        }
        break;
      case "press":
        await page.keyboard.press(step.key);
        break;
      case "scroll":
        if (!t) await page.mouse.wheel(0, step.y);
        break;
      case "wait":
        if (t) await t.waitFor({ state: "visible", timeout: 30_000 });
        else await page.waitForTimeout(step.ms ?? 500);
        break;
      case "upload": {
        const file = path.join(HERE, "fixtures", step.file);
        const isInput = await t.evaluate((el) => el instanceof HTMLInputElement && el.type === "file");
        if (isInput) await t.setInputFiles(file);
        else {
          const chooser = page.waitForEvent("filechooser");
          await t.click();
          await (await chooser).setFiles(file);
        }
        break;
      }
      case "py": {
        const id = new URL(page.url()).pathname.split("/").filter(Boolean).pop() ?? "";
        const fill = (a) =>
          a.replaceAll("{base}", base).replaceAll("{org}", ids.org).replaceAll("{brand}", ids.brand).replaceAll("{id}", id);
        runPy(step.script, (step.args ?? []).map(fill));
        break;
      }
      case "ring":
      case "zoom":
        break;
      default:
        throw new Error(`unknown step ${step.do}`);
    }
  }

  const scenes = [];
  for (const chapter of script.chapters) {
    for (const scene of chapter.scenes) {
      if (scene.type !== "app") {
        scenes.push({ id: scene.id, type: scene.type, shots: [], events: [] });
        continue;
      }
      const page = scene.as ? await ctx.as(scene.as) : owner;
      filming = scene.id;
      page.__glitches = [];
      try {
        if (scene.route) await page.goto(route(base, scene.route));
        for (const step of scene.setup ?? []) {
          await perform(page, step, {}, false);
          learnBase(page);
        }
        if (scene.setup?.length && scene.route) await page.goto(route(base, scene.route));
        const start = await shoot(page);
        // The address the scene's pictures last showed. A click's page change can land while
        // its picture is taken, or only during the wait after it, so the address is compared
        // once the step and its picture are done.
        let shown = new URL(page.url()).pathname;
        const events = [];
        for (const [i, step] of (scene.steps ?? []).entries()) {
          const ev = { step: i, do: step.do, line: step.line ?? null, scale: step.scale ?? null, middle: step.middle ?? null };
          if (step.do === "type") ev.text = await expandText(step.text);
          await perform(page, step, ev, true);
          learnBase(page);
          if (!["ring", "zoom", "wait", "py"].includes(step.do)) ev.after = await shoot(page);
          const now = new URL(page.url()).pathname;
          // The step opened another page: the film takes the scene's caption away with it.
          if (now !== shown) ev.navigated = true;
          shown = now;
          events.push(ev);
        }
        scenes.push({ id: scene.id, type: "app", start, events, url: new URL(page.url()).pathname });
      } catch (err) {
        await page.screenshot({ path: path.join(outDir, `failed-${scene.id}.png`) }).catch(() => {});
        throw new Error(`scene ${scene.id}: ${err.message}`);
      }
    }
  }
  writeFileSync(
    path.join(outDir, "rec.json"),
    JSON.stringify({ viewport: VIEWPORT, dsf, scenes, glitches, clocks }, null, 1),
  );
  await browser.close();
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  main().catch((err) => {
    console.error(err.stack ?? String(err));
    process.exit(1);
  });
}

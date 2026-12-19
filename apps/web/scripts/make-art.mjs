// Draws the app's gold-on-emerald icons as SVG files in public/art/icons.
//
// Each icon is our own design: an emerald tile with depth, a gold rim and gloss, and a gold
// embossed symbol. The symbols' line drawings come from Lucide (ISC licence, already a
// dependency), so the set stays consistent. Run after changing the list:
//   node apps/web/scripts/make-art.mjs
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const out = path.join(here, "../public/art/icons");
const require = createRequire(path.join(here, "../package.json"));
const icons = path.join(path.dirname(require.resolve("lucide-react/package.json")), "dist/esm/icons");

/** Icon name → Lucide drawing. Names are what lib/art.ts and the landing page use. */
export const ICONS = {
  "alarm-clock": "alarm-clock",
  archive: "archive",
  "badge-check": "badge-check",
  "banknote-arrow-up": "banknote-arrow-up",
  bell: "bell",
  binoculars: "binoculars",
  bot: "bot",
  building: "building-2",
  calendar: "calendar-days",
  "chart-column": "chart-column",
  "circle-pause": "circle-pause",
  clapperboard: "clapperboard",
  "clipboard-list": "clipboard-list",
  coins: "coins",
  compass: "compass",
  contact: "contact",
  flame: "flame",
  "flask-conical": "flask-conical",
  gift: "gift",
  globe: "globe",
  handshake: "handshake",
  history: "history",
  hourglass: "hourglass",
  house: "house",
  images: "images",
  inbox: "inbox",
  key: "key-round",
  library: "library-big",
  lightbulb: "lightbulb",
  "list-checks": "list-checks",
  magnet: "magnet",
  mail: "mail",
  megaphone: "megaphone",
  "message-circle": "message-circle",
  "message-quote": "message-square-quote",
  "messages-square": "messages-square",
  "notebook-pen": "notebook-pen",
  package: "package",
  paintbrush: "paintbrush",
  palette: "palette",
  "party-popper": "party-popper",
  plug: "plug",
  receipt: "receipt",
  rocket: "rocket",
  "scroll-text": "scroll-text",
  search: "search",
  settings: "settings",
  "shield-check": "shield-check",
  "shopping-bag": "shopping-bag",
  smartphone: "smartphone",
  sparkles: "sparkles",
  sprout: "sprout",
  star: "star",
  target: "target",
  "trending-up": "trending-up",
  users: "users",
  wallet: "wallet",
};

const attrs = (o) =>
  Object.entries(o)
    .filter(([k]) => k !== "key")
    .map(([k, v]) => `${k.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}="${v}"`)
    .join(" ");

const shapes = (node) => node.map(([tag, a]) => `<${tag} ${attrs(a)}/>`).join("");

function svg(node) {
  const glyph = shapes(node);
  // 128 × 128: a darker base under the tile gives it thickness; the symbol sits a little
  // above centre with a dark emboss under its gold strokes and a pale catch-light above.
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">
<defs>
<linearGradient id="e" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1fb487"/><stop offset=".5" stop-color="#0b7454"/><stop offset="1" stop-color="#05432f"/></linearGradient>
<radialGradient id="h" cx=".3" cy=".18" r=".75"><stop offset="0" stop-color="#7ff0c6" stop-opacity=".55"/><stop offset=".5" stop-color="#2bc792" stop-opacity=".12"/><stop offset="1" stop-color="#000" stop-opacity="0"/></radialGradient>
<linearGradient id="r" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff3c4"/><stop offset=".3" stop-color="#e9b949"/><stop offset=".55" stop-color="#a8740f"/><stop offset=".8" stop-color="#f2cf6b"/><stop offset="1" stop-color="#9a6a0c"/></linearGradient>
<linearGradient id="g" x1="0" y1="0" x2="24" y2="24" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#fff8dc"/><stop offset=".35" stop-color="#f6d270"/><stop offset=".65" stop-color="#d9a12a"/><stop offset="1" stop-color="#f9e29a"/></linearGradient>
<linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".42"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>
</defs>
<rect x="10" y="14" width="108" height="108" rx="30" fill="#032a1e"/>
<rect x="10" y="12" width="108" height="106" rx="30" fill="#05382a"/>
<rect x="10" y="6" width="108" height="106" rx="30" fill="url(#e)"/>
<rect x="10" y="6" width="108" height="106" rx="30" fill="url(#h)"/>
<rect x="11.5" y="7.5" width="105" height="103" rx="28.5" fill="none" stroke="url(#r)" stroke-width="3"/>
<path d="M22 30c0-9 7-15 16-15h52c9 0 16 6 16 15v6c-26 10-58 10-84 0z" fill="url(#s)"/>
<g transform="translate(30 25) scale(2.833)" fill="none" stroke-linecap="round" stroke-linejoin="round">
<g transform="translate(.2 .55)" stroke="#022419" stroke-opacity=".7" stroke-width="2.3">${glyph}</g>
<g stroke="url(#g)" stroke-width="2.1">${glyph}</g>
<g transform="translate(-.18 -.22)" stroke="#fffbe9" stroke-opacity=".55" stroke-width=".5">${glyph}</g>
</g>
</svg>
`;
}

/** A Lucide drawing; older names are re-exports of the current file, so follow them. */
async function drawing(file) {
  const at = path.join(icons, `${file}.mjs`);
  const mod = await import(pathToFileURL(at).href);
  if (mod.__iconData) return mod.__iconData.node;
  const target = /from '\.\/([a-z0-9-]+)\.mjs'/.exec(readFileSync(at, "utf8"))?.[1];
  if (!target) throw new Error(`no drawing for ${file}`);
  return drawing(target);
}

mkdirSync(out, { recursive: true });
for (const f of readdirSync(out)) if (f.endsWith(".svg")) rmSync(path.join(out, f));
for (const [name, file] of Object.entries(ICONS)) {
  writeFileSync(path.join(out, `${name}.svg`), svg(await drawing(file)));
}
console.log(`${Object.keys(ICONS).length} icons in ${out}`);

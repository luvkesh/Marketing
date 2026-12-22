/**
 * Pictures the films draw with: the app's 3D icons, the channels' official logos and the
 * AutoGrow X logo, as data URLs. Shared by overlays.mjs and motion.mjs.
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

export const HERE = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(HERE, "../..");
export const require = createRequire(path.join(ROOT, "apps/web/package.json"));

export const b64 = (file) => readFileSync(file).toString("base64");
const font = (spec) => {
  try {
    return b64(require.resolve(spec));
  } catch {
    return null;
  }
};
export const SORA = font("@fontsource-variable/sora/files/sora-latin-wght-normal.woff2");
export const SERIF = font("@fontsource/instrument-serif/files/instrument-serif-latin-400-italic.woff2");
export const SERIF_UP = font("@fontsource/instrument-serif/files/instrument-serif-latin-400-normal.woff2");

// brand:<key> is the channel's official logo from apps/web/lib/channel-brands.ts, drawn the
// way ChannelLogo draws it (owner, 2026-12-21: "why are we not using the official WhatsApp
// logo everywhere where it's relevant").
const { CHANNEL_BRANDS, INSTAGRAM_GRADIENT } = await import(pathToFileURL(path.join(ROOT, "apps/web/lib/channel-brands.ts")).href);
export function brandSvg(key) {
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
// The product's own place in a scene is a square, so it gets the app icon there; the wide
// word mark came out as a thin line. logo() is the word mark, for the title and end cards.
const appIcon = () => `data:image/svg+xml;base64,${b64(path.join(HERE, "assets/autogrowx-icon.svg"))}`;
export const icon = (name) =>
  name === "brand:autogrowx"
    ? appIcon()
    : name.startsWith("brand:")
    ? `data:image/svg+xml;base64,${Buffer.from(brandSvg(name.slice(6))).toString("base64")}`
    : `data:image/webp;base64,${b64(path.join(ROOT, "apps/web/public/art/icons", `${name}.webp`))}`;
export const logo = () => `data:image/svg+xml;base64,${b64(path.join(HERE, "assets/autogrowx-logo.svg"))}`;
export const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

/**
 * For the Academy lesson on references and limits (08.02): the business of academy-ai-post
 * with two pictures of its own in the Media library, each with its right to use recorded, so
 * the library shows "OK to use" beside the photo it has no right to. Sample pictures added by
 * upload: one made by the stand-in picture maker is badged "Practice file: not for posting".
 */
import { fileURLToPath } from "node:url";

import { fixture as aiPost } from "./academy-ai-post.mjs";
import { picture } from "./lib/studio.mjs";

const PICTURES = [
  ["Cottage at dusk", "cottage-at-dusk.jpg"],
  ["Balcony chai at dawn", "chai-on-a-cottage-balcony.jpg"],
];

export async function fixture(ctx) {
  const made = await aiPost(ctx);
  const { page } = ctx;
  for (const [title, file] of PICTURES) {
    await picture(page, title, fileURLToPath(new URL(`./assets/generated/${file}`, import.meta.url)));
  }
  await page.goto(`/o/${made.org}/b/${made.brand}/home`);
  return made;
}

import { deflateSync } from "node:zlib";

import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

function crc32(data: Buffer): number {
  let crc = ~0;
  for (const byte of data) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return ~crc >>> 0;
}

function chunk(type: string, data: Buffer): Buffer {
  const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const check = Buffer.alloc(4);
  check.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, check]);
}

/** A real one-colour PNG: the API decodes the photo, so it must be a genuine image. */
function photo(width: number, height: number, [r, g, b]: [number, number, number]): Buffer {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 2, 0, 0, 0], 8);
  const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(width * 3, Buffer.from([r, g, b]))]);
  const pixels = Buffer.concat(Array.from({ length: height }, () => row));
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(pixels)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

test("snap a photo: one product photo becomes studio pictures, paid for once", async ({ browser }) => {
  test.setTimeout(120_000);
  const page = await onboard(browser, `photo-${Date.now()}@example.test`, "Pickle Co", "Main");
  await openPage(page, "Studio");
  await page.getByRole("link", { name: "Snap a photo" }).click();
  await expect(page.getByRole("heading", { name: "Snap a photo" })).toBeVisible();
  const make = page.getByRole("button", { name: "Make pictures" });
  const looks = page.getByRole("list", { name: "Looks" });
  await hydrated(make);

  // Nothing is made without a photo, or without saying whose photo it is.
  await make.click();
  await expect(page.getByText("Take or choose a photo first.")).toBeVisible();
  await page.getByLabel("Take or choose a photo").setInputFiles({
    name: "jar.png",
    mimeType: "image/png",
    buffer: photo(400, 300, [200, 30, 30]),
  });
  await page.getByLabel("What is it?").fill("Mango pickle jar");
  await make.click();
  await expect(page.getByText("Tick the box to say this is your own photo.")).toBeVisible();
  await page.getByLabel("This is my own photo, and I may use it in my marketing.").check();

  // The price is shown before anything is made: the cut-out once, and the painted look.
  await looks.getByText("Marble counter").click();
  await expect(page.getByTestId("photo-cost")).toContainText("This costs at most $0.14");
  await make.click();
  const pictures = page.getByTestId("studio-picture");
  await expect(pictures).toHaveCount(2, { timeout: 60_000 });
  const white = pictures.filter({ hasText: "Mango pickle jar · Clean white" });
  const marble = pictures.filter({ hasText: "Mango pickle jar · Marble counter" });
  // The first picture pays for the cut-out; the painted one for its background.
  await expect(white.getByText("Cost $0.07")).toBeVisible();
  await expect(marble.getByText("Cost $0.07")).toBeVisible();
  await expect(white.getByRole("img", { name: "Mango pickle jar · Clean white" })).toBeVisible({ timeout: 30_000 });
  await expect(marble.getByRole("img", { name: "Mango pickle jar · Marble counter" })).toBeVisible({ timeout: 30_000 });
  await expect(make).toBeEnabled();

  // The photo is kept: the same look again costs nothing, and a new plain look is free.
  await page.reload();
  await hydrated(make);
  await page.getByRole("radiogroup", { name: "Photo" }).getByText("Mango pickle jar", { exact: true }).click();
  await looks.getByText("Warm cream").click();
  await make.click();
  await expect(pictures).toHaveCount(2, { timeout: 60_000 });
  await expect(pictures.filter({ hasText: "Clean white" }).getByText("Made before: no charge")).toBeVisible();
  await expect(pictures.filter({ hasText: "Warm cream" }).getByText("Free")).toBeVisible();

  // A post for one picture needs a goal; with none, the page says so instead of failing.
  const cream = pictures.filter({ hasText: "Warm cream" });
  await expect(cream.getByRole("img")).toBeVisible({ timeout: 30_000 });
  await cream.getByRole("button", { name: "Write a post for it" }).click();
  await expect(cream.getByText("Set a goal first")).toBeVisible();

  // Everything is in the Media library, saying how it was made.
  await openPage(page, "Media library");
  const files = page.getByTestId("asset");
  await expect(files.filter({ hasText: "Mango pickle jar (cut-out)" })).toContainText(
    "Product cut out of your photo with Practice pictures, $0.07",
  );
  await expect(files.filter({ hasText: "Mango pickle jar · Marble counter" })).toContainText(
    "Studio picture from your photo, marble look, shape 1:1, background made with Practice pictures, $0.07",
  );
  await expect(files.filter({ hasText: "Mango pickle jar · Warm cream" })).toContainText("drawn here at no cost");

  // With a goal, the post is planned for approval: the plan names what the picture shows.
  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  await page.getByLabel("Name", { exact: true }).fill("More orders");
  await page.getByRole("button", { name: "Add goal" }).click();
  await expect(page.getByText('Goal "More orders" added.')).toBeVisible();
  await openPage(page, "Studio");
  await page.getByRole("link", { name: "Snap a photo" }).click();
  await hydrated(make);
  await page.getByRole("radiogroup", { name: "Photo" }).getByText("Mango pickle jar", { exact: true }).click();
  await make.click();
  const again = pictures.filter({ hasText: "Clean white" });
  await expect(again.getByText("Made before: no charge")).toBeVisible({ timeout: 60_000 });
  await again.getByRole("button", { name: "Write a post for it" }).click();
  await again.getByLabel("Anything to say? (optional)").fill("Fresh batch this week.");
  await again.getByRole("button", { name: "Plan the post" }).click();
  await expect(again.getByText("Post planned")).toBeVisible();

  // A short video from the same picture: the price is on the button before anything is asked.
  await again.getByRole("button", { name: "Make a short video" }).click();
  await expect(again.getByTestId("video-from-picture")).toContainText("It costs $0.50, charged only once it is made");
  await again.getByRole("button", { name: "Make the video for $0.50" }).click();
  await expect(again.getByText("Video started")).toBeVisible();

  await again.getByRole("link", { name: "See the plan" }).click();
  await expect(page.getByText("Shows Mango pickle jar")).toBeVisible();
  await expect(page.getByText("Fresh batch this week.")).toBeVisible();
});

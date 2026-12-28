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

/** A real one-colour PNG: the API decodes photos, so it must be a genuine image. */
function photo(width: number, height: number): Buffer {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 2, 0, 0, 0], 8);
  const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(width * 3, Buffer.from([180, 140, 120]))]);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(Buffer.concat(Array.from({ length: height }, () => row)))),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

test("starring you: record your voice once, star in your videos, then delete it for good", async ({ browser }) => {
  test.setTimeout(180_000);
  const page = await onboard(browser, `starring-${Date.now()}@example.test`, "Chai Co", "Main");
  // The browser's microphone: a steady tone, so the recording is real audio of a real length.
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const ctx = new AudioContext();
      const tone = ctx.createOscillator();
      const out = ctx.createMediaStreamDestination();
      tone.connect(out);
      tone.start();
      return out.stream;
    };
  });

  // A photo of the member, with the right to use it.
  await openPage(page, "Media library");
  await page.getByLabel("Title", { exact: true }).first().fill("Me at the shop");
  await page.getByLabel("Image", { exact: true }).setInputFiles({ name: "me.png", mimeType: "image/png", buffer: photo(600, 750) });
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(page.getByText("Uploaded and checked.")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("asset").filter({ hasText: "Me at the shop" }).getByRole("link", { name: "Me at the shop" }).click();
  await page.getByText("Record the right to use").click();
  await page.getByLabel("How you have the right").selectOption("owned");
  await page.getByRole("button", { name: "Save right to use" }).click();
  await expect(page.getByText("Right to use saved.")).toBeVisible();

  await openPage(page, "Video maker");
  await page.getByRole("link", { name: "Starring You" }).click();
  // The tone above is put in on the next page load.
  await page.waitForURL("**/videos/starring-you");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Starring You" })).toBeVisible();
  await expect(page.getByTestId("consent-script")).toContainText("Main");

  // Too short a recording is refused in the browser, before anything is sent.
  const record = page.getByRole("button", { name: "Start recording" });
  await hydrated(record);
  await record.click();
  await page.getByRole("button", { name: "Stop recording" }).click();
  await expect(page.getByText(/Keep talking for at least 30 s/)).toBeVisible();

  await record.click();
  await page.waitForTimeout(31_500);
  await page.getByRole("button", { name: "Stop recording" }).click();
  await expect(page.getByText("Your recording is kept and checked.")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByLabel("Listen to your recording")).toBeVisible();

  await page.getByLabel("Me at the shop").check();
  await page.getByRole("textbox", { name: "Your name" }).fill("Asha");
  await page.getByRole("checkbox", { name: /This is me in the photos/ }).check();
  await page.getByRole("button", { name: "Put me in my videos" }).click();
  const card = page.getByTestId("starring-you");
  await expect(card.getByText("Your own voice")).toBeVisible({ timeout: 30_000 });
  await expect(card.getByText("Asha")).toBeVisible();

  // The member shows among the people in videos, with their own face and voice.
  await page.goto(page.url().replace(/\/starring-you$/, "/people"));
  await expect(page.getByText("Own face and voice")).toBeVisible();

  // Deleted for good: the page offers to start again.
  await page.goto(page.url().replace(/\/people$/, "/starring-you"));
  await card.getByRole("button", { name: "Delete my face and voice for good" }).click();
  await expect(page.getByRole("button", { name: "Start recording" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("starring-you")).toHaveCount(0);
});

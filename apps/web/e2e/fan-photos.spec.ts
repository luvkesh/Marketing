import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

// A 1×1 PNG unless FAN_PHOTO_FILE names a real photo (for screenshots): the API reads the bytes.
const PHOTO = process.env.FAN_PHOTO_FILE
  ? {
      name: "fan.jpg",
      mimeType: "image/jpeg",
      buffer: readFileSync(process.env.FAN_PHOTO_FILE),
    }
  : {
      name: "fan.png",
      mimeType: "image/png",
      buffer: Buffer.from(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
        "base64",
      ),
    };
const SHOTS = process.env.FAN_PHOTO_SHOTS;

test("fan photos: ask, keep their yes, share the photo, stop it when they change their mind", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const page = await onboard(
    browser,
    `fans-${Date.now()}@example.test`,
    "Sea Breeze Stays",
    "Sea Breeze",
  );
  await openPage(page, "Fan photos");
  await expect(page.getByRole("heading", { name: "Fan photos" })).toBeVisible();
  await expect(page.getByText("No fan photos yet")).toBeVisible();

  const link = page.getByLabel("Link to the post");
  await hydrated(link);
  await link.fill("https://www.instagram.com/p/C1seabreeze/");
  await page.getByLabel("Who posted it").fill("@goa_trips");
  await page.getByRole("button", { name: "Add", exact: true }).click();

  const card = page.getByTestId("fan-photo").first();
  await expect(card.getByText("@goa_trips on Instagram")).toBeVisible();
  const ask = card.getByLabel("Message for you to send");
  await expect(ask).toHaveValue(/#YesSeaBreeze/);
  await card.getByRole("button", { name: "I sent it" }).click();
  await expect(card.getByText("Waiting for their answer")).toBeVisible();

  // A yes needs their words and the tick that it came from them.
  await card.getByLabel("What they said").fill("Of course! #YesSeaBreeze");
  await card.getByRole("button", { name: "Save their yes" }).click();
  await expect(card.getByText("Tick the box")).toBeVisible();
  await card.getByLabel("What they said").fill("Of course! #YesSeaBreeze");
  await card.getByLabel("This came from @goa_trips, who posted it").check();
  await card.getByRole("button", { name: "Save their yes" }).click();
  await expect(
    page.getByTestId("fan-photo-wall").getByText("Said yes: add the photo"),
  ).toBeVisible();

  await openPage(page, "Media library");
  await page
    .getByLabel("Title", { exact: true })
    .first()
    .fill("Goa trips beach");
  await page.getByLabel("Image", { exact: true }).setInputFiles(PHOTO);
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(page.getByText("Uploaded and checked.")).toBeVisible({
    timeout: 30_000,
  });

  await openPage(page, "Fan photos");
  await card
    .getByLabel("Their photo")
    .selectOption({ label: "Goa trips beach" });
  await card.getByRole("button", { name: "Use this file" }).click();
  await expect(card.getByText("Ready to use.")).toBeVisible();
  await expect(card.getByText("📸 @goa_trips on Instagram")).toBeVisible();
  await expect(
    page
      .getByTestId("fan-photo-wall")
      .getByRole("img", { name: "Photo by @goa_trips" }),
  ).toBeVisible();
  await card.getByText("The record").click();
  await expect(
    card.getByText("@goa_trips said yes in a comment."),
  ).toBeVisible();
  if (SHOTS)
    await page.screenshot({
      path: `${SHOTS}/1-fan-photos-desktop.png`,
      fullPage: true,
    });

  await card.getByText("They changed their mind").click();
  await card
    .getByLabel("What they said (optional)")
    .fill("Please take it down");
  await card.getByRole("button", { name: "Stop using it" }).click();
  await expect(card.getByText("Stopped. The photo is archived")).toBeVisible();
  await expect(page.getByTestId("fan-photo-wall")).toHaveCount(0);
  if (SHOTS)
    await page.screenshot({
      path: `${SHOTS}/2-fan-photos-stopped.png`,
      fullPage: true,
    });
});

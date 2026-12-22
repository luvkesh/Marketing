import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

/**
 * The Academy as a course (owner, 2026-12-22: "it should feel like a complete course", "the
 * user should look forward to finish all of them in 1 go"). No film is published in this
 * setup (there is no guide videos bucket), so this also checks that a lesson without its
 * video does not look broken: it says the video is being made and still gives the class.
 */
test("Academy: a course to follow from lesson 1, with a class to do and progress that is kept", async ({ browser }) => {
  const page = await onboard(browser, `academy-${Date.now()}@example.test`, "Academy Co", "Main");
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await openPage(page, "Academy");

  // Two courses. The new one leads with its progress and one button.
  await expect(page.getByRole("heading", { name: "The AI marketing director course" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Channel crash course" })).toBeVisible();
  await expect(page.getByText("0 of 48 finished")).toBeVisible();
  const path = page.getByRole("region", { name: "Your path through the course" });
  await expect(path.locator(".mos-path-step")).toHaveCount(24);
  await expect(path.locator(".mos-lesson")).toHaveCount(48);
  await expect(path.locator('.mos-lesson[data-state="next"]')).toHaveCount(1);
  await expect(path.locator('.mos-lesson[data-state="next"]')).toContainText("Lesson 1");

  await page.getByRole("link", { name: "Start the course", exact: true }).click();
  await page.waitForURL(/\/academy\/academy-director-mindset$/);
  const place = page.getByTestId("lesson-place");
  await expect(place).toContainText("Chapter 1 of 24");
  await expect(place).toContainText("Lesson 1 of 48");
  // The video is not made yet: the page says so and shows no dead player.
  await expect(page.getByTestId("video-coming-soon")).toContainText("The video for this lesson is being made");
  await expect(page.locator("video")).toHaveCount(0);

  // The lesson as a class: the challenge, a brief to copy, what to check, what to practise.
  const lesson = page.getByRole("region", { name: "Your turn: do it with AI" });
  for (const step of ["The challenge", "Give the AI this brief", "Check the AI's answer", "Practise in the app"])
    await expect(lesson.getByRole("heading", { name: step })).toBeVisible();
  const brief = lesson.getByTestId("brief");
  await expect(brief).toContainText("Sunrise Holidays");
  const copy = lesson.getByRole("button", { name: "Copy the brief" });
  await hydrated(copy);
  await copy.click();
  await expect(lesson.getByRole("button", { name: "Copied" })).toBeVisible();
  expect((await page.evaluate(() => navigator.clipboard.readText())).trim()).toBe((await brief.innerText()).trim());
  await expect(lesson.locator(".mos-checks > li")).not.toHaveCount(0);
  // "Try it" is a plain link to a page of the menu: it sends and changes nothing.
  await expect(lesson.getByRole("link", { name: "Open Home" })).toHaveAttribute("href", /\/home$/);

  // Finished by hand: the course counts it and the next lesson is one press away.
  const mark = page.getByRole("button", { name: "Mark as finished" });
  await hydrated(mark);
  await mark.click();
  await expect(page.getByRole("button", { name: "Finished: mark as not finished" })).toBeVisible();
  await expect(place).toContainText("1 finished");
  await page.getByRole("link", { name: /^Next: Meet your AI team/ }).click();
  await page.waitForURL(/\/academy\/academy-meet-your-ai-team$/);
  await expect(page.getByTestId("lesson-place")).toContainText("Lesson 2 of 48");
  await expect(page.getByRole("link", { name: "Lesson 1", exact: true })).toBeVisible();

  // The same class in Hindi, headings and all.
  await page.goto(`${page.url()}?lang=hi`);
  await expect(page.locator("#class-title")).toHaveText("अब आपकी बारी: AI के साथ कीजिए");
  await expect(page.getByTestId("brief")).toContainText(/[\u0900-\u097F]{3}/);
  await expect(page.locator('section[lang="hi"]')).toHaveCount(1);

  // Back in the Academy the course remembers: one done, lesson 2 next.
  await openPage(page, "Academy");
  await expect(page.getByText("1 of 48 finished")).toBeVisible();
  await expect(page.getByRole("link", { name: "Continue learning", exact: true })).toHaveAttribute(
    "href",
    /\/academy\/academy-meet-your-ai-team$/,
  );
  const again = page.getByRole("region", { name: "Your path through the course" });
  await expect(again.locator('.mos-lesson[data-state="done"]')).toHaveCount(1);
  await expect(again.locator('.mos-lesson[data-state="next"]')).toContainText("Lesson 2");

  // Search still looks through every course and says where each lesson sits.
  await page.getByLabel("Search lessons").fill("whatsapp");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.waitForURL(/[?&]q=whatsapp/);
  await expect(page.getByRole("heading", { name: /^\d+ lessons?$/ })).toBeVisible();
  await expect(page.getByText(/The AI marketing director course · Lesson \d+ of 48/).first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Your path through the course" })).toHaveCount(0);
});

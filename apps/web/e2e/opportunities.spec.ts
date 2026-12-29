import { expect, test } from "@playwright/test";

import { hydrated, onboard, openPage } from "./helpers";

test("opportunities: scored in code with a breakdown, reweighted with a preview, and decided", async ({ browser }) => {
  const stamp = Date.now();
  const page = await onboard(browser, `opportunities-${stamp}@example.test`, "Opportunity Works", "Main");

  // What an opportunity is scored on: weighted objectives, an audience, a research finding.
  await openPage(page, "Goals");
  await page.waitForURL(/\/objectives$/);
  for (const name of ["Revenue growth", "Brand awareness"]) {
    await page.getByLabel("Name", { exact: true }).fill(name);
    await page.getByRole("button", { name: "Add goal" }).click();
    await expect(page.getByText(`Goal "${name}" added.`)).toBeVisible();
  }
  await page.getByLabel("Revenue growth importance").fill("60");
  await page.getByLabel("Brand awareness importance").fill("40");
  await page.getByRole("button", { name: "Save weights" }).click();
  await expect(page.getByText("Saved as version 1.")).toBeVisible();

  await openPage(page, "Customer groups");
  await page.waitForURL(/\/audiences$/);
  await page.getByLabel("Name", { exact: true }).fill("Weekend explorers");
  await page.getByLabel("Places").fill("Mumbai, Pune");
  await page.getByRole("button", { name: "Save group" }).click();
  await expect(page.getByText('Customer group "Weekend explorers" saved.')).toBeVisible();

  await openPage(page, "Research");
  const reference = page.getByRole("region", { name: "Add a reference" });
  await reference.getByLabel("Title").fill("Monsoon travel outlook");
  await reference.getByLabel("Publisher").fill("Example Research");
  await reference.getByRole("button", { name: "Add reference" }).click();
  await expect(reference.getByText('Source "Monsoon travel outlook" added.')).toBeVisible();
  const record = page.getByRole("region", { name: "Record a finding" });
  await record.getByLabel("Topic").fill("Seasonal demand");
  await record.getByLabel("Finding").fill("Hill stations gain in the monsoon.");
  await record.getByRole("checkbox", { name: /Monsoon travel outlook/ }).check();
  await record.getByRole("button", { name: "Record finding" }).click();
  await expect(record.getByText('Finding recorded under "Seasonal demand".')).toBeVisible();

  await openPage(page, "Ideas");
  await expect(page.getByText("Prioritization, not prediction", { exact: false })).toBeVisible();
  await expect(page.getByText("No open ideas")).toBeVisible();

  const add = page.getByRole("region", { name: "Add an idea" });
  await add.getByLabel("Topic").fill("Monsoon hill-station guides");
  await add.getByRole("button", { name: "Add research, risks and ratings" }).click();
  await add.getByLabel("Risks").fill("Landslide closures can make guides outdated.");
  await add.getByRole("checkbox", { name: "Revenue growth" }).check();
  await add.getByRole("checkbox", { name: "Weekend explorers" }).check();
  await add.getByRole("checkbox", { name: "Hill stations gain in the monsoon. (grade C)" }).check();
  await add.getByLabel("Fits your customers").selectOption("4");
  await add.getByLabel("Effort").selectOption("2");
  await add.getByLabel("Risk", { exact: true }).selectOption("1");
  await add.getByRole("button", { name: "Add idea" }).click();
  // (0.3x0.6 + 0.15x0.75 + 0.2x0.5 + 0.1x0.75 + 0.1x1) / 0.85 = 66.8
  await expect(add.getByText("Added with a score of 66.8.")).toBeVisible();

  await add.getByLabel("Topic").fill("Visa explainers");
  await add.getByLabel("Effort").selectOption("3");
  await add.getByRole("button", { name: "Add idea" }).click();
  await expect(add.getByText("Added. It has no score until more is known.")).toBeVisible();

  const guides = page.getByRole("article", { name: "Monsoon hill-station guides" });
  await expect(guides.getByRole("heading", { name: "1. Monsoon hill-station guides" })).toBeVisible();
  await expect(guides.getByLabel("Score")).toHaveText("66.8 points");
  await expect(guides.getByText("100% known")).toBeVisible();
  await guides.getByRole("button", { name: "Show details" }).click();
  await expect(guides.getByRole("row", { name: /Fits your goals 60% 30% 35\.3% 21\.2/ })).toBeVisible();
  await expect(guides.getByRole("row", { name: "Search demand Unavailable: Not measured yet, so it is left out of how much is known." })).toBeVisible();
  await expect(guides.getByText("Landslide closures can make guides outdated.")).toBeVisible();
  await expect(guides.getByText("Grade C")).toBeVisible();

  const visas = page.getByRole("article", { name: "Visa explainers" });
  await expect(visas.getByLabel("Score")).toHaveText("No score");
  await expect(visas.getByText("Too little is known to score it: under half of what can be known is known.")).toBeVisible();
  // Missing is never zero.
  await visas.getByRole("button", { name: "Show details" }).click();
  await expect(visas.getByRole("row", { name: "Fits your customers Unavailable: Fit with your customers not rated." })).toBeVisible();

  // A preview ranks with other weights and saves nothing.
  const weights = page.getByRole("region", { name: "What counts in the score" });
  await weights.getByRole("button", { name: "Change the weights" }).click();
  await expect(weights.getByText("Using the defaults")).toBeVisible();
  // The page holds an edit form per idea and hydrates later: wait until React owns this one.
  await hydrated(weights.getByRole("button", { name: "Preview ranking" }));
  await weights.getByLabel("Fits your goals importance").fill("100");
  await weights.getByRole("button", { name: "Preview ranking" }).click();
  const preview = weights.getByRole("region", { name: "Preview" });
  await expect(preview.getByRole("row", { name: "1 Monsoon hill-station guides 66.8 63.7" })).toBeVisible();
  await expect(preview.getByRole("row", { name: "2 Visa explainers No score No score" })).toBeVisible();
  await page.reload();
  // The panel opened before the reload is open again (a Refresh keeps the place, #open=…).
  await expect(weights.getByRole("button", { name: "Hide the weights" })).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByRole("region", { name: "What counts in the score" }).getByText("Using the defaults")).toBeVisible();
  await hydrated(weights.getByRole("button", { name: "Save weights" }));

  await weights.getByLabel("Fits your goals importance").fill("100");
  await weights.getByRole("button", { name: "Save weights" }).click();
  await expect(weights.getByText("Saved as version 1; 2 scores changed.")).toBeVisible();
  await expect(guides.getByLabel("Score")).toHaveText("63.7 points");
  await page.getByRole("button", { name: "How the score works" }).click();
  await expect(page.getByText("factor weights version 1", { exact: false })).toBeVisible();

  // Decisions: accepted, then planned; the other rejected with a reason.
  await guides.getByRole("button", { name: "Accept" }).click();
  await expect(guides.getByText("Accepted", { exact: true })).toBeVisible();
  await guides.getByRole("button", { name: "Mark planned" }).click();
  await expect(guides).toHaveCount(0);
  await visas.getByText("Reject…", { exact: true }).click();
  await visas.getByLabel("Why it is not pursued").fill("Covered well by the embassy sites.");
  await visas.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(page.getByText("No open ideas")).toBeVisible();

  await page.getByRole("link", { name: "Planned", exact: true }).click();
  await expect(page.getByRole("article", { name: "Monsoon hill-station guides" }).getByText("Planned", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Rejected", exact: true }).click();
  const rejected = page.getByRole("article", { name: "Visa explainers" });
  await expect(rejected.getByText("Why: Covered well by the embassy sites.")).toBeVisible();
  await rejected.getByRole("button", { name: "Reopen" }).click();
  await expect(page.getByText("Nothing rejected")).toBeVisible();
});

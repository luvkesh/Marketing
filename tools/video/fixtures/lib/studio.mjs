/**
 * Helpers for fixtures that need approved content: the same path through the Studio as the
 * e2e tests (apps/web/e2e/studio-helpers.ts), through the app's own screens. The person who
 * writes is never the one who approves (the workflow refuses it), so a marketer writes and
 * the owner approves.
 */

import { runPy } from "../../python.mjs";

/** A day `days` from now, as the calendar form takes it. */
export function dayFromNow(days) {
  return new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
}

/** The brand's path (/o/<org>/b/<brand>) of the page. */
export function brandPath(page) {
  const m = /^\/o\/[^/]+\/b\/[^/]+/.exec(new URL(page.url()).pathname);
  if (!m) throw new Error(`not on a brand page: ${page.url()}`);
  return m[0];
}

/** A goal (once) and one planned calendar entry for it. */
export async function planEntry(page, topic, placement, day, { goal = "More bookings", kpi } = {}) {
  const base = brandPath(page);
  await page.goto(`${base}/objectives`);
  if (!(await page.getByText(goal, { exact: true }).count())) {
    await page.getByLabel("Name", { exact: true }).fill(goal);
    await page.getByRole("button", { name: "Add goal" }).click();
    await page.getByText(`Goal "${goal}" added.`).waitFor();
  }
  await page.goto(`${base}/calendar`);
  const plan = page.getByRole("region", { name: "Plan an entry" });
  await plan.getByLabel("Topic").fill(topic);
  await plan.getByLabel("Day").fill(day);
  await plan.getByLabel("Time").fill("10:00");
  await plan.getByLabel("Channel and format").selectOption({ label: placement });
  await plan.getByLabel("Goal it serves").selectOption({ label: goal });
  const k = plan.getByLabel("Number that shows if it worked");
  if (kpi) await k.selectOption({ label: kpi });
  else await k.selectOption({ index: 1 });
  await plan.getByRole("button", { name: "Add to calendar" }).click();
  await plan.getByText(`"${topic}" planned.`).waitFor();
}

/** Invites `email` as a marketer; returns their signed-in page on the same brand. */
export async function marketer(browser, owner, email) {
  const base = brandPath(owner);
  const origin = new URL(owner.url()).origin;
  await owner.goto(`${base}/team`);
  const form = owner.getByRole("region", { name: "Invite someone" });
  await form.getByLabel("Email", { exact: true }).fill(email);
  await form.getByLabel("Role").selectOption("marketer");
  await form.getByRole("button", { name: "Create invitation" }).click();
  await form.getByText(`Invitation for ${email} created.`).waitFor();
  const link = await form.getByLabel("Invitation link").inputValue();
  const page = await (await browser.newContext({ baseURL: origin, viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(30_000);
  await page.goto(link);
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/invitations/**");
  await page.getByRole("button", { name: "Accept and join" }).click();
  await page.waitForURL("**/home");
  await page.goto(`${origin}${base}/home`);
  return page;
}

/**
 * Sends the version on screen for checks. Approving it waits until the QA team has read it
 * (mos.creative.qa.not_passed_reason), and the recorder runs no worker, so
 * tests/e2e_qa_team_reads.py reads it as the QA team's workflow would.
 */
export async function sendForChecks(page) {
  await page.getByRole("button", { name: "Send for checks" }).click();
  await page.getByTestId("qa-panel").getByTestId("qa-check").first().waitFor();
  const [, , org, , brand] = brandPath(page).split("/");
  const out = runPy("tests/e2e_qa_team_reads.py", [org, brand]);
  if (!/^read \d+$/.test(out.split("\n").at(-1))) throw new Error(`the QA team did not read it:\n${out}`);
}

/**
 * Brief, main version and channel version of the latest calendar entry, each approved by
 * the owner. Returns the channel version's address.
 */
export async function approvedAdaptation(owner, writer, { idea, headline, message, text, channelText, media = [] }) {
  const base = brandPath(writer);
  await writer.goto(`${base}/studio`);
  // Today's Studio leads with the AI's creation box: writing by hand sits under "Your briefs".
  await writer.getByRole("button", { name: "Write a brief yourself" }).click();
  await writer.getByLabel("Calendar entry").selectOption({ index: 1 });
  await writer.getByLabel("Key messages").fill(message);
  await writer.getByRole("button", { name: "Start brief" }).click();
  await writer.waitForURL(/\/studio\/briefs\//);
  await writer.getByRole("button", { name: "Send for review" }).click();
  await writer.getByRole("button", { name: "Back to draft" }).waitFor();
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve brief" }).click();
  await owner.getByText("Approved. The main version can be written now.").waitFor();

  await writer.reload();
  await writer.getByRole("link", { name: "Write it yourself" }).click();
  await writer.getByLabel("The idea").fill(idea);
  await writer.getByLabel("Headline").fill(headline);
  await writer.getByLabel("Main message").fill(message);
  await writer.getByLabel("Text", { exact: true }).fill(text);
  await writer.getByRole("button", { name: "Save version" }).click();
  await writer.waitForURL(/\/studio\/content\//);
  await sendForChecks(writer);
  await owner.goto(writer.url());
  await owner.getByRole("button", { name: "Approve content" }).click();
  await owner.getByText("Approved. Channel versions can be made now.").waitFor();

  await writer.reload();
  await writer.getByRole("link", { name: "Make a channel version" }).click();
  await writer.getByRole("button", { name: "Continue" }).click();
  const copy = writer.getByLabel("Text", { exact: true });
  // Typing before the editor has loaded can leave the old text in the field.
  for (let i = 0; i < 15; i++) {
    await copy.fill(channelText);
    if ((await copy.inputValue()) === channelText) break;
    await writer.waitForTimeout(1000);
  }
  for (const title of media) await writer.getByLabel(`Use ${title}`).check();
  await writer.getByRole("button", { name: "Save channel version" }).click();
  await writer.waitForURL(/\/studio\/adaptations\//);
  await sendForChecks(writer);
  await writer.getByTestId("qa-panel").getByText("Within the format's limits").waitFor();
  const url = writer.url();
  await owner.goto(url);
  await owner.getByRole("button", { name: "Approve channel version" }).click();
  await owner.getByText("Approved for this channel.").waitFor();
  return url;
}

/** Connects a practice (simulated) account on Connected accounts. */
export async function practiceAccount(page, platform, name, id) {
  await page.goto(`${brandPath(page)}/integrations`);
  await page.getByLabel("Platform").selectOption({ label: platform });
  await page.getByLabel("Display name").fill(name);
  await page.getByLabel("Account ID").fill(id);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByText(`"${name}" connected.`).first().waitFor();
}

/** Uploads a picture to the Media library and records the brand's right to use it. */
export async function picture(page, title, file) {
  await page.goto(`${brandPath(page)}/assets`);
  const read = (await import("node:fs")).readFileSync(file).toString("base64");
  // Posts take JPEG or PNG: a WebP picture is turned into a JPEG by the browser itself.
  const jpeg = file.endsWith(".jpg") ? read : await page.evaluate(async (b64) => {
    const img = new Image();
    img.src = `data:image/webp;base64,${b64}`;
    await img.decode();
    const c = document.createElement("canvas");
    c.width = img.naturalWidth; c.height = img.naturalHeight;
    c.getContext("2d").drawImage(img, 0, 0);
    return c.toDataURL("image/jpeg", 0.92).split(",")[1];
  }, read);
  await page.getByLabel("Title", { exact: true }).first().fill(title);
  await page.getByLabel("Image", { exact: true }).setInputFiles({ name: "picture.jpg", mimeType: "image/jpeg", buffer: Buffer.from(jpeg, "base64") });
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await page.getByText("Uploaded and checked.").waitFor({ timeout: 30_000 });
  await page.getByTestId("asset").filter({ hasText: title }).getByRole("link", { name: title }).click();
  await page.getByText("Record the right to use").click();
  await page.getByRole("button", { name: "Save right to use" }).click();
  await page.getByText("Right to use saved.").waitFor();
}

/**
 * Presses "Make budget" on the filled-in form (`make`). The first one of a sign-in goes
 * straight on to the owner's second factor, and is made on the way back with what was typed.
 */
export async function saveBudget(page, make) {
  await make.getByRole("button", { name: "Make budget" }).click();
  const code = page.getByLabel("Authentication code");
  const made = page.getByText("Budget made. Spends in its currency and scope are held against it from now on.");
  await code.or(made).first().waitFor();
  if (await code.isVisible()) {
    await code.fill(process.env.MOS_VIDEO_STEP_UP_CODE || "246810");
    await page.getByRole("button", { name: "Confirm" }).click();
    await made.waitFor();
  }
}

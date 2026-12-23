import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { en } from "@/lib/i18n/en";
import { hi } from "@/lib/i18n/hi";
import { DECLINED_TEXT } from "@/lib/tenants";

/** Fixes from the verifier's second pass (v1): each checked where the page says it. */
const root = join(__dirname, "..");
const read = (path: string) => readFileSync(join(root, path), "utf8");
const brand = "app/o/[org]/b/[brand]";

describe("verifier's second pass", () => {
  it("shows the brand's own not-found page for an address no page answers", () => {
    const page = read(`${brand}/[...missing]/page.tsx`);
    expect(page).toContain('import { notFound } from "next/navigation"');
    expect(page).toMatch(/notFound\(\);/);
  });

  it("translates the account menu's role line", () => {
    expect(en["shell.role"]).toBe("Role");
    expect(hi["shell.role"]).not.toBe(en["shell.role"]);
    expect(read("components/app-shell.tsx")).toContain("{labels.account.role}: {roleName}");
  });

  it("puts a new invitation link on its own line under the row's buttons", () => {
    const team = read(`${brand}/team/page.tsx`);
    expect(team).toContain("[&>form>*:not(:last-child)]:order-last [&>form>*:not(:last-child)]:basis-full");
    expect(team).toMatch(/submitLabel="New link"[\s\S]*?className="contents"/);
    expect(team).toContain("confirm it&apos;s you with your sign-in code");
  });

  it("scrolls to the plan form when Choose is pressed", () => {
    const choices = read(`${brand}/plan/plan-choices.tsx`);
    expect(choices).toMatch(/<Link href=\{`\$\{base\}\?choose=\$\{plan\.key\}#choose-plan`\}>/);
    expect(choices).toContain("scroll-mt-20");
  });

  it("tells only people who may ask to pick a plan below", () => {
    const page = read(`${brand}/plan/page.tsx`);
    expect(page).toMatch(/canAsk\s*\?\s*"To change it, pick a plan below\."\s*:\s*notAsking/);
    // Who asks is named from the rights, own roles too (v1-N07).
    expect(page).toContain('whoCan("org.update"');
  });

  it("tells the Super Admin they can cancel a deletion themselves", () => {
    const page = read(`${brand}/export/page.tsx`);
    expect(page).toContain("you can cancel the deletion here");
    expect(page).not.toContain("your Super Admin can cancel");
  });

  it("says a paused scheduled task is paused once", () => {
    expect(read(`${brand}/schedules/actions.ts`)).not.toContain("It will not run until someone resumes it");
  });

  it("calls the owner role Super Admin wherever a person reads it", () => {
    for (const file of [
      "lib/how-it-works.ts",
      `${brand}/payment-links/page.tsx`,
      `${brand}/ads/actions.ts`,
      `${brand}/ads/[campaign]/proposal-actions.ts`,
      "lib/form.ts",
      `${brand}/setup/actions.ts`,
      `${brand}/calendar/month-plan/[kit]/page.tsx`,
      `${brand}/page-tests/page.tsx`,
      `${brand}/schedules/page.tsx`,
      "app/o/create-org-form.tsx",
    ]) {
      const strings = read(file).match(/"[^"\n]*"|`[^`\n]*`/g) ?? [];
      for (const s of strings) expect(s, file).not.toMatch(/\b(an|the|its|account's) owner('s)?\b/i);
    }
  });

  it("names channels, and offers them as a choice on AI permissions", () => {
    expect(read(`${brand}/policies/page.tsx`)).toContain("` · ${channelName(d.channel)}`");
    const autonomy = read(`${brand}/autonomy/page.tsx`);
    expect(autonomy).toMatch(/<Select id="channel" name="channel"/);
    expect(autonomy).toContain("channelChoices(");
    expect(autonomy).not.toContain('list="channel-list"');
  });

  it("asks people with no Connect button to ask, not to press Connect", () => {
    expect(read(`${brand}/integrations/page.tsx`)).toMatch(/canManage\s*\?\s*"Press Connect/);
  });

  it("confirms a declined plan request in the back office", () => {
    expect(DECLINED_TEXT).toContain("Request declined");
    expect(read("app/admin/actions.ts")).toContain("redirect(`/admin/tenants/${orgId}?declined=1`)");
    expect(read("app/admin/tenants/[id]/page.tsx")).toContain('search.declined === "1"');
  });
});

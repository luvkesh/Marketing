import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { approvalSignInIntro, approvalTarget, linkOpening, linkRecipient, type LinkAccount } from "@/lib/approval-links";
import { approvalTabTitle, closedMessage, requestSummary } from "@/lib/approvals";

const ORG = "01a29413-5368-7a9c-bde5-5394988675a0";
const BRAND = "01a29ecc-0000-7000-8000-00000000a001";
const APPROVAL = "01a29ecc-0000-7000-8000-0000000000a9";
const OWNER = "01a29ecc-0000-7000-8000-000000000001";
const APPROVER = "01a29ecc-0000-7000-8000-000000000002";
const target = approvalTarget(ORG, BRAND, APPROVAL)!;

const owner: LinkAccount = { slot: 0, email: "owner@example.test", id: OWNER, member: true };
const approver: LinkAccount = { slot: 1, email: "appr@example.test", id: APPROVER, member: true };
const outsider: LinkAccount = { slot: 2, email: "me@example.test", id: "01a29ecc-0000-7000-8000-000000000003", member: false };

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");

describe("a digest link names its recipient (t4-1)", () => {
  it("reads only a whole id from ?for=", () => {
    expect(linkRecipient(APPROVER.toUpperCase())).toBe(APPROVER);
    expect(linkRecipient("someone@example.test")).toBeNull();
    expect(linkRecipient([APPROVER])).toBeNull();
    expect(linkRecipient(undefined)).toBeNull();
  });

  it("opens as the recipient even when the creator used the business last", () => {
    expect(linkOpening([owner, approver], APPROVER, target)).toEqual({ kind: "as", slot: 1 });
  });

  it("asks, naming who it would open as, when the recipient is not signed in here", () => {
    const opening = linkOpening([owner], APPROVER, target);
    expect(opening).toEqual({
      kind: "ask",
      signIn: `/auth/login?add=1&returnTo=${encodeURIComponent(target)}`,
      openAs: { slot: 0, email: "owner@example.test" },
    });
  });

  it("offers only to sign in when no account here is in the business (t4-2)", () => {
    const opening = linkOpening([outsider], APPROVER, target);
    expect(opening.kind === "ask" && opening.openAs).toBeNull();
  });

  it("opens as before for a link sent before (no ?for=), with nobody signed in, or when the API could not say", () => {
    expect(linkOpening([owner, approver], null, target)).toEqual({ kind: "usual" });
    expect(linkOpening([], APPROVER, target)).toEqual({ kind: "usual" });
    expect(linkOpening([{ ...owner, id: null }], APPROVER, target)).toEqual({ kind: "usual" });
  });

  it("the short link's page uses it, and still works without ?for=", () => {
    const page = read("../app/a/[org]/[brand]/[approval]/page.tsx");
    expect(page).toContain("linkOpening(");
    expect(page).toContain("withAccount(target, opening.slot)");
    expect(page).toContain('kind: "usual"');
  });
});

describe("a member of another business is offered to sign in as the right one (t4-2)", () => {
  it("accessHelp says not_member with an add-account link back to the page", () => {
    const auth = read("../lib/auth.ts");
    expect(auth).toContain('kind: "not_member"');
    expect(auth).toContain('new URLSearchParams({ add: "1", returnTo })');
    const notFound = read("../app/not-found.tsx");
    expect(notFound).toContain("Sign in with another account");
  });
});

describe("digest page wording", () => {
  it("t4-8: a brand that is not the person's does not claim they had it", () => {
    const en = read("../lib/i18n/en.ts");
    expect(en).not.toContain("You no longer have access to this brand");
    expect(read("../app/not-found.tsx")).not.toContain("You no longer have access");
  });

  it("t4-9: the sign-in screen says why when it came from a digest", () => {
    expect(approvalSignInIntro(target)).toContain("waiting for your approval");
    expect(approvalSignInIntro(`/o/${ORG}/b/${BRAND}/approvals`)).toContain("waits for your approval");
    expect(approvalSignInIntro(`/o/${ORG}/b/${BRAND}/calendar`)).toBeNull();
    expect(read("../app/sign-in/page.tsx")).toContain("approvalSignInIntro(returnTo)");
  });

  it("t4-10: the tab names the request", () => {
    expect(approvalTabTitle("Change a website page")).toBe("Change a website page · Approval");
    expect(read("../app/o/[org]/b/[brand]/approvals/[approval]/page.tsx")).toContain("generateMetadata");
  });

  it("t4-7: an already decided request does not blame someone else, and the request page stays", () => {
    expect(closedMessage("already_decided")).not.toContain("Someone else");
    expect(closedMessage("already_decided", "request")).toContain("another tab or device");
    expect(read("../app/o/[org]/b/[brand]/approvals/actions.ts")).toContain('optional(form, "from") === "request"');
  });

  it("t4-12: your own request is not 'from your team', and the tick fits what it is", () => {
    expect(requestSummary("pending", true, false, true)).toBe("One request of yours. It goes ahead only with a yes.");
    expect(requestSummary("pending", true, false)).toContain("from your team");
    expect(read("../app/o/[org]/b/[brand]/approvals/[approval]/page.tsx")).toContain(
      'drafted={!request.action_type.startsWith("content.")}',
    );
  });
});

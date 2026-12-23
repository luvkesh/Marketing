import { describe, expect, it } from "vitest";

import { disconnectQuestion, lastProblem, signInMessage, signInReturn } from "@/lib/integrations";

const org = "11111111-1111-1111-1111-111111111111";
const brand = "22222222-2222-2222-2222-222222222222";
const setup = `/o/${org}/b/${brand}/setup?step=accounts`;

describe("signInReturn", () => {
  it("goes back to the guided setup it was started from", () => {
    expect(signInReturn(setup, org, brand)).toEqual({ href: setup, label: "Back to setup" });
  });

  it("refuses other sites, other brands and Connected accounts itself", () => {
    expect(signInReturn(null, org, brand)).toBeNull();
    expect(signInReturn("https://evil.example/o", org, brand)).toBeNull();
    expect(signInReturn("//evil.example/setup", org, brand)).toBeNull();
    expect(signInReturn(`/o/${org}/b/other/setup`, org, brand)).toBeNull();
    expect(signInReturn(`/o/${org}/b/${brand}/integrations`, org, brand)).toBeNull();
    expect(signInReturn(`/o/${org}/b/${brand}/`, org, brand)).toBeNull();
  });

  it("names another page of the brand plainly", () => {
    expect(signInReturn(`/o/${org}/b/${brand}/home`, org, brand)?.label).toBe("Back to where you were");
  });
});

describe("account words", () => {
  it("hides the last problem once disconnected and rewords the old expiry text", () => {
    expect(lastProblem({ status: "revoked", last_error: "credential expired; reconnect the account" })).toBeNull();
    expect(lastProblem({ status: "expired", last_error: "credential expired; reconnect the account" })).toBe(
      "The sign-in expired. Reconnect the account.",
    );
    expect(lastProblem({ status: "error", last_error: null })).toBeNull();
  });

  it("says what disconnecting stops before it happens", () => {
    expect(disconnectQuestion("Main site", "Google")).toBe(
      'Disconnect "Main site"? Your AI team stops reading its numbers and can no longer post to it. To connect it again, you sign in with Google again.',
    );
    expect(disconnectQuestion("Page", null)).toMatch(/You can connect it again later\.$/);
  });

  it("explains a sign-in ended by disconnecting its accounts", () => {
    expect(signInMessage("accounts_disconnected")).toBe(
      "You disconnected the accounts from this sign-in, so it can't connect more.",
    );
  });
});

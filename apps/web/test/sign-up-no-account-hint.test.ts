/**
 * Security round three (owner 2026-12-27: "yes"): signing up never says an address
 * already has an account. A stranger sees the same "we emailed a code" step a new account
 * gets; the owner of the address who typed their real password is signed in.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const workos = vi.hoisted(() => ({
  createAccount: vi.fn(),
  signInWithPassword: vi.fn(),
  signInWithCode: vi.fn(),
  sendCode: vi.fn(),
}));
const own = vi.hoisted(() => ({
  clearPending: vi.fn(),
  readPending: vi.fn(),
  signedIn: vi.fn(),
  visitor: vi.fn(async () => ({})),
  keep: vi.fn(),
  writePending: vi.fn(),
}));

vi.mock("@/lib/workos", async (original) => ({
  ...(await original<typeof import("@/lib/workos")>()),
  ...workos,
}));
vi.mock("@/lib/own-sign-in", () => own);
vi.mock("@/lib/second-step", () => ({ SecondStepProblem: class extends Error {}, start: vi.fn(), startFirstPhone: vi.fn(), verify: vi.fn() }));

beforeEach(() => {
  vi.clearAllMocks();
  workos.sendCode.mockResolvedValue(true);
  own.readPending.mockResolvedValue(null);
});

function form(fields: Record<string, string>): FormData {
  const f = new FormData();
  for (const [k, v] of Object.entries(fields)) f.set(k, v);
  return f;
}

describe("sign-up for an address that already has an account", () => {
  it("shows a stranger the same code step as a new account, and says nothing about the account", async () => {
    const { ownSignIn } = await import("@/app/sign-in/own-actions");
    workos.createAccount.mockResolvedValue("exists");
    workos.signInWithPassword.mockResolvedValue({ ok: false, error: "That email or password isn't right." });
    const state = await ownSignIn({ step: "sign_up", email: "" }, form({ intent: "sign_up", email: "taken@example.com", password: "a-long-guess-123" }));
    expect(state.step).toBe("verify");
    expect(state.email).toBe("taken@example.com");
    expect(JSON.stringify(state)).not.toMatch(/already|account/i);
    expect(workos.sendCode).toHaveBeenCalledWith("taken@example.com");

    // The code emailed is a sign-in code: typing it on the same step signs its owner in.
    workos.signInWithCode.mockResolvedValue({ ok: false, error: "That code isn't right." });
    const typed = await ownSignIn(state, form({ intent: "verify", email: "taken@example.com", code: "123456" }));
    expect(workos.signInWithCode).toHaveBeenCalledWith("taken@example.com", "123456", {});
    expect(typed.step).toBe("verify");
  });
});

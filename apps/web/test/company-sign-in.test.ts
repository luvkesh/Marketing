import { describe, expect, it } from "vitest";

import { isOrganizationId } from "../lib/company-sign-in";

describe("company sign-in", () => {
  it("passes on only WorkOS-shaped organization ids", () => {
    expect(isOrganizationId("org_01HRDMC6CM357W30QMHMQ96Q0S")).toBe(true);
    expect(isOrganizationId("org_01hrdmc6cm357w30qmhmq96q0s")).toBe(false);
    expect(isOrganizationId("org_01HRDMC6CM357W30QMHMQ96Q0S&prompt=none")).toBe(false);
    expect(isOrganizationId("conn_01HRDMC6CM357W30QMHMQ96Q0S")).toBe(false);
    expect(isOrganizationId("")).toBe(false);
    expect(isOrganizationId(null)).toBe(false);
  });
});

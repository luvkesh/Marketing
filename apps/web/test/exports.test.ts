import { describe, expect, it } from "vitest";

import { ROLE_PERMISSIONS } from "@/lib/roles";
import {
  type DataExport,
  dataMessage,
  daysLeft,
  deletionNotice,
  fileSize,
  inProgress,
  stalled,
  type OrgDeletion,
  rowCount,
  STATUS,
} from "@/lib/exports";
import { visibleNav } from "@/lib/nav";

const made = (status: DataExport["status"], stalled = false): DataExport => ({
  id: status,
  status,
  requested_by_email: "owner@example.test",
  created_at: "2026-12-13T10:00:00Z",
  finished_at: null,
  expires_at: null,
  size_bytes: null,
  sha256: null,
  tables: {},
  error: null,
  stalled,
});

describe("data export", () => {
  it("is in the navigation for owners only", () => {
    expect(visibleNav(ROLE_PERMISSIONS["owner"]!).find((i) => i.segment === "export")?.label).toBe("Export & delete");
    for (const role of ["admin", "marketer", "approver", "analyst", "viewer"]) {
      expect(visibleNav(ROLE_PERMISSIONS[role]!).map((i) => i.segment)).not.toContain("export");
    }
  });

  it("refreshes only while an export is queued or being made", () => {
    expect(inProgress([made("ready"), made("failed"), made("expired")])).toBe(false);
    expect(inProgress([made("ready"), made("queued")])).toBe(true);
    expect(inProgress([made("running")])).toBe(true);
    expect(inProgress([])).toBe(false);
  });

  it("stops waiting on an export stuck far longer than usual, and offers to start again", () => {
    expect(inProgress([made("queued", true)])).toBe(false);
    expect(stalled([made("queued", true)])).toBe(true);
    expect(stalled([made("running", true)])).toBe(true);
    expect(stalled([made("queued"), made("failed")])).toBe(false);
  });

  it("labels every status in words", () => {
    expect(STATUS.running.label).toBe("Being made");
    expect(STATUS.expired.tone).toBe("neutral");
    expect(STATUS.failed.tone).toBe("danger");
  });

  it("formats sizes and counts records without people", () => {
    expect(fileSize(null)).toBe("");
    expect(fileSize(1)).toBe("1 byte");
    expect(fileSize(812)).toBe("812 bytes");
    expect(fileSize(4300)).toBe("4.2 KB");
    expect(fileSize(13 * 1024 * 1024)).toBe("13.0 MB");
    expect(fileSize(3 * 1024 ** 4)).toBe("3072.0 GB");
    expect(rowCount({ organization: 1, brand: 2, membership: 3, people: 3 })).toBe(6);
  });

  it("confirms what was done", () => {
    expect(dataMessage("queued")).toMatch(/^Export queued/);
    expect(dataMessage(["queued", "x"])).toMatch(/^Export queued/);
    expect(dataMessage("deletion_scheduled")).toMatch(/paused now/);
    expect(dataMessage("deletion_cancelled")).toMatch(/until someone releases the pause/);
    expect(dataMessage("other")).toBeNull();
    expect(dataMessage(undefined)).toBeNull();
  });

  it("says when a scheduled deletion happens", () => {
    const now = new Date("2026-12-13T10:00:00Z");
    const deletion = (purge_after: string, status: OrgDeletion["status"] = "scheduled"): OrgDeletion => ({
      id: "d",
      status,
      requested_by_email: "owner@example.test",
      reason: null,
      created_at: "2026-12-13T09:00:00Z",
      purge_after,
    });
    expect(daysLeft("2027-01-12T10:00:00Z", now)).toBe(30);
    expect(daysLeft("2026-12-13T11:00:00Z", now)).toBe(1);
    expect(daysLeft("2026-12-12T10:00:00Z", now)).toBe(0);
    expect(deletionNotice(deletion("2027-01-12T10:00:00Z"), now)).toBe(
      "This organization will be deleted in 30 days. Everything is paused until then.",
    );
    expect(deletionNotice(deletion("2026-12-14T10:00:00Z"), now)).toMatch(/deleted in 1 day\./);
    // t3-S2: under a day it says the hours, never "in 1 day" with minutes left.
    expect(deletionNotice(deletion("2026-12-14T09:00:00Z"), now)).toMatch(/deleted in less than 23 hours\./);
    expect(deletionNotice(deletion("2026-12-13T10:10:00Z"), now)).toMatch(/deleted in less than an hour\./);
    expect(deletionNotice(deletion("2026-12-13T11:30:00Z"), now)).toMatch(/deleted in less than 2 hours\./);
    expect(deletionNotice(deletion("2026-12-15T09:00:00Z"), now)).toMatch(/deleted in 2 days\./);
    // Just scheduled (a few seconds already gone): still "in 30 days", as the e2e spec reads.
    expect(deletionNotice(deletion("2027-01-12T09:59:55Z"), now)).toMatch(/deleted in 30 days\./);
    expect(deletionNotice(deletion("2026-12-13T09:00:00Z"), now)).toMatch(/deleted today\./);
    expect(deletionNotice(deletion("2026-12-13T09:00:00Z", "purging"), now)).toBe(
      "This organization's data is being deleted now.",
    );
  });
});

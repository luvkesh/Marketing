import { describe, expect, it } from "vitest";

import { type DataExport, exportMessage, fileSize, inProgress, rowCount, STATUS } from "@/lib/exports";
import { visibleNav } from "@/lib/nav";

const made = (status: DataExport["status"]): DataExport => ({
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
});

describe("data export", () => {
  it("is in the navigation for owners only", () => {
    expect(visibleNav("owner").map((i) => i.segment)).toContain("export");
    for (const role of ["admin", "marketer", "approver", "analyst", "viewer"]) {
      expect(visibleNav(role).map((i) => i.segment)).not.toContain("export");
    }
  });

  it("refreshes only while an export is queued or being made", () => {
    expect(inProgress([made("ready"), made("failed"), made("expired")])).toBe(false);
    expect(inProgress([made("ready"), made("queued")])).toBe(true);
    expect(inProgress([made("running")])).toBe(true);
    expect(inProgress([])).toBe(false);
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

  it("confirms a queued export only", () => {
    expect(exportMessage("queued")).toMatch(/^Export queued/);
    expect(exportMessage(["queued", "x"])).toMatch(/^Export queued/);
    expect(exportMessage("other")).toBeNull();
    expect(exportMessage(undefined)).toBeNull();
  });
});

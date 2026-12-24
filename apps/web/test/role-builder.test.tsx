import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { RoleBuilder } from "@/components/role-builder";
import { BASE_RIGHTS } from "@/lib/team";
import { ROLE_PERMISSIONS } from "@/lib/roles";

const GIVABLE = [...ROLE_PERMISSIONS.admin!];

/** Each tile's checkbox for a right: checked and disabled. */
function tile(html: string, right: string): { checked: boolean; disabled: boolean } | null {
  const input = [...html.matchAll(/<input[^>]*>/g)]
    .map((m) => m[0])
    .find((i) => i.includes(`value="${right}"`) && i.includes('type="checkbox"'));
  if (!input) return null;
  return { checked: /\schecked(=|\s|>|\/)/.test(input), disabled: /\sdisabled(=|\s|>|\/)/.test(input) };
}

describe("the role builder (t2-01, t2-08)", () => {
  it("holds the viewer's rights as its base, as the API's OWN_ROLE_BASE", () => {
    expect(new Set(BASE_RIGHTS)).toEqual(ROLE_PERMISSIONS.viewer);
  });

  it("shows the base rights ticked and fixed, with a plain note, and posts them", () => {
    const html = renderToStaticMarkup(
      <RoleBuilder idPrefix="r" givable={GIVABLE} privileged={[]} initialRights={["approvals.decide"]} starters={false} />,
    );
    for (const right of BASE_RIGHTS) {
      expect(tile(html, right)).toEqual({ checked: true, disabled: true });
      expect(html).toContain(`type="hidden" name="right" value="${right}"`);
    }
    expect(tile(html, "approvals.decide")).toEqual({ checked: true, disabled: false });
    expect(tile(html, "creative.write")).toEqual({ checked: false, disabled: false });
    expect(html).toContain("Every role has this");
    expect(html).toContain("These are always on.");
  });

  it("keeps the base for an older role saved without it", () => {
    const html = renderToStaticMarkup(
      <RoleBuilder idPrefix="r" givable={GIVABLE} privileged={[]} initialRights={["content.approve"]} starters={false} />,
    );
    expect(tile(html, "org.read")).toEqual({ checked: true, disabled: true });
  });
});

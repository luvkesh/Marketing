/**
 * The people on a Studio page by name: who wrote a version, whose step ran its checks and who
 * else can approve it. Reading the team needs `members.read`; without it the page says
 * "a person" and "someone else on your team" instead.
 */
import type { ApiClient } from "@mos/api-client";
import { can, ROLE_PERMISSIONS } from "@/lib/roles";

export type Team = {
  /** Names (or email addresses) by user id. */
  names: Record<string, string>;
  /** The other active members who can approve content in this brand, by name; null when
   * the team could not be read. */
  otherApprovers: string[] | null;
};

type Member = { user_id: string; email: string; name?: string | null; role: string; status: string; brand_ids?: string[] | null };

/** Pure part of `teamOf`, for tests. */
export function teamFrom(members: readonly Member[] | null, me: string, brand: string): Team {
  if (!members) return { names: {}, otherApprovers: null };
  const names = Object.fromEntries(members.map((m) => [m.user_id, m.name || m.email]));
  const others = members.filter(
    (m) => m.user_id !== me && m.status === "active" && (m.brand_ids == null || m.brand_ids.includes(brand)),
  );
  // A custom role's permissions are not known here, so who approves is not known either.
  if (others.some((m) => m.role === "custom")) return { names, otherApprovers: null };
  const otherApprovers = others.filter((m) => can(ROLE_PERMISSIONS[m.role] ?? new Set<string>(), "content.approve")).map((m) => m.name || m.email);
  return { names, otherApprovers };
}

export async function teamOf(client: ApiClient, org: string, brand: string, me: string): Promise<Team> {
  const listed = await client.GET("/api/v1/orgs/{org_id}/members", { params: { path: { org_id: org } } }).catch(() => null);
  return teamFrom(listed?.data ?? null, me, brand);
}

/** "Asha", "Asha or Ravi", "Asha, Ravi or Meera"; "someone else on your team" when unknown. */
export function whoElse(people: readonly string[] | null): string {
  if (!people || people.length === 0) return "someone else on your team";
  if (people.length === 1) return people[0]!;
  return `${people.slice(0, -1).join(", ")} or ${people.at(-1)}`;
}

/** Who wrote a version, in words. */
export function writtenBy(version: { author_type: string; author_user_id?: string | null }, ai: string, names: Readonly<Record<string, string>>): string {
  if (version.author_type === "agent") return ai;
  return (version.author_user_id && names[version.author_user_id]) || "a person";
}

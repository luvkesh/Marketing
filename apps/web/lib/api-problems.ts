import { isProblem } from "@mos/api-client";

/**
 * Whether the API refused a request only because an id in its address is not an id at all
 * (`/ads/abc`): every validation error names a path parameter. Such an address was mistyped
 * or cut short, so the page it stands for does not exist; a bad query value or body is a
 * different mistake and stays an error.
 */
export function addressNotValid(status: number, error: unknown): boolean {
  if (status !== 422 || !isProblem(error) || error.code !== "validation_failed") return false;
  const errors = error.detail;
  if (!Array.isArray(errors) || errors.length === 0) return false;
  return errors.every((e: unknown) => {
    const loc = (e as { loc?: unknown } | null)?.loc;
    return Array.isArray(loc) && loc[0] === "path";
  });
}

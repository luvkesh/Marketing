/**
 * A six-digit code as typed or pasted: "123 456" and "123-456" (as an email may show it)
 * count as 123456. Anything longer is cut after six characters; the caller checks the digits.
 */
export function cleanCode(typed: string): string {
  return typed.replace(/[\s-]/g, "").slice(0, 6);
}

/**
 * An address with a broken %-escape (a link cut in the middle of a character by WhatsApp or
 * an SMS) makes Next.js fail with a bare 500 when it decodes a page's parameters. Such an
 * address is shown the not-found card instead: the pay pages' card for a public link
 * (/pay, /l), the app's own page for anything else. Null when it decodes.
 */
export function brokenAddressRewrite(pathname: string): string | null {
  try {
    decodeURIComponent(pathname);
    return null;
  } catch {
    return /^\/(pay|l)(\/|$)/.test(pathname) ? "/pay/gone" : "/_broken-address";
  }
}

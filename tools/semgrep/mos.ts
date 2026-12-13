// Examples for .semgrep/mos.yml (not application code).
export function storage(token: string) {
  // ruleid: mos-web-no-browser-storage
  localStorage.setItem("token", token);
  // ruleid: mos-web-no-browser-storage
  window.sessionStorage.getItem("token");
}

export function html(markup: string) {
  // ruleid: mos-web-no-raw-html
  return { dangerouslySetInnerHTML: { __html: markup } };
}

export function amounts(raw: string) {
  // ruleid: mos-web-money-not-float
  const price = parseFloat(raw);
  // ok: mos-web-money-not-float
  const count = Number.parseInt(raw, 10);
  return [price, count];
}

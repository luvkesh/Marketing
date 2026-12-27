import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { CurrencyPicker, findCurrencies } from "@mos/ui";
import { CURRENCY_LIST } from "@mos/ui/currencies";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { VoiceGuide } from "@/components/voice-guide";
import { currencyNames, documentLang, pageLang, roleName, translator } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { hi } from "@/lib/i18n/hi";
import { HI_GROUPS, HI_PAGES } from "@/lib/i18n/nav";
import { pauseStatus } from "@/lib/pauses";
import { ROLES } from "@/lib/team";

vi.mock("next/navigation", () => ({ usePathname: () => "/o/1/b/2/home" }));

const read = (path: string) => readFileSync(fileURLToPath(new URL(`../${path}`, import.meta.url)), "utf8");

describe("the document's language (A01)", () => {
  it("is the person's language only on a brand's pages, whose menu and top bar are translated", () => {
    expect(documentLang("/o/a/b/c/home", "hi-IN")).toBe("hi-IN");
    expect(documentLang("/o/a/b/c", "hi-IN")).toBe("hi-IN");
    for (const english of ["/", "/sign-in", "/o", "/o/a", "/o/a/stop", "/invitations/a/b", ""]) {
      expect(documentLang(english, "hi-IN"), english).toBe("en-IN");
    }
    expect(documentLang("/o/a/b/c/home", "en-IN")).toBe("en-IN");
    expect(read("app/layout.tsx")).toContain("<html lang={lang}");
  });

  it("marks a page's own content English unless that page is translated", () => {
    expect(pageLang("home", "hi-IN")).toBe("en-IN");
    expect(pageLang("budgets", "hi-IN")).toBe("en-IN");
    expect(pageLang(undefined, "hi-IN")).toBe("en-IN");
    expect(pageLang("preferences", "hi-IN")).toBe("hi-IN");
    expect(pageLang("preferences", "en-IN")).toBe("en-IN");
    const shell = read("components/app-shell.tsx");
    expect(shell).toContain("lang={pageLang(segmentOf(pathname, base), locale)}");
    expect(shell).toContain("document.documentElement.lang = locale");
    expect(read("app/o/[org]/b/[brand]/not-found.tsx")).toContain("<div lang={locale}>");
  });
});

describe("the frame's words come from the catalogues (A02, A03)", () => {
  it("leaves no English words written in the shell or the voice guide", () => {
    const shell = read("components/app-shell.tsx").split("export const ENGLISH_FRAME")[0]!;
    const rest = read("components/app-shell.tsx").split("export function AppShell")[1]!;
    for (const words of [
      "Add another business",
      "Sign in with a different email",
      "Switch to another brand",
      ">All brands<",
      "Add a brand",
      "Skip to content",
      '"Open the menu"',
      '"Close the menu"',
      "Approvals: ",
      '"Approvals"',
      '"Demo data"',
      ": switch brand",
    ]) {
      expect(rest, words).not.toContain(words);
    }
    expect(shell).toContain("export interface FrameLabels");
    const voice = read("components/voice-guide.tsx");
    expect(voice).not.toContain('"Voice guide');
    expect(voice).not.toContain("Hear this page&apos;s");
  });

  it("names the voice guide in Hindi", () => {
    const t = translator("hi-IN");
    const html = renderToStaticMarkup(
      <VoiceGuide
        base="/o/1/b/2"
        labels={{ label: t("shell.voice"), on: t("shell.voice.on"), off: t("shell.voice.off"), again: t("shell.voice.again") }}
      />,
    );
    expect(html).toContain('aria-label="आवाज़ वाली गाइड"');
  });

  it("gives the brand layout every frame word in the person's language", () => {
    const layout = read("app/o/[org]/b/[brand]/layout.tsx");
    for (const key of Object.keys(en).filter((k) => k.startsWith("shell.") && k !== "shell.pause.status")) {
      expect(layout, key).toContain(`t("${key}"`);
    }
    expect(layout).toContain("locale={locale}");
  });

  it("says the role in the person's language, and a business's own role as it wrote it", () => {
    const t = translator("hi-IN");
    expect(roleName("owner", null, t)).toBe("सुपर एडमिन");
    expect(roleName("viewer", null, t)).toBe("व्यूअर");
    expect(roleName("custom", "Travel desk", t)).toBe("Travel desk");
    expect(roleName("custom", null, t)).toBe("अपनी भूमिका");
    // English names match the Team page's.
    const english = translator("en-IN");
    for (const r of ROLES) expect(roleName(r.value, null, english)).toBe(r.label);
    expect(roleName("custom", null, english)).toBe("Own role");
  });
});

describe("the currency picker in Hindi (A04)", () => {
  const names = currencyNames("hi-IN")!;

  it("names currencies in Hindi, and none for English", () => {
    expect(names.INR).toBe("भारतीय रुपया");
    expect(currencyNames("en-IN")).toBeUndefined();
    expect(Object.keys(names).length).toBeGreaterThan(CURRENCY_LIST.length / 2);
  });

  it("shows the Hindi name and Hindi words", () => {
    const html = renderToStaticMarkup(
      <CurrencyPicker id="c" name="currency" defaultValue="INR" names={names} labels={{ hint: "चिह्न" }} />,
    );
    expect(html).toContain("भारतीय रुपया");
    expect(html).not.toContain("Indian Rupee");
    const prefs = read("app/o/[org]/b/[brand]/preferences/page.tsx");
    expect(prefs).toContain("names={currencyNames(locale)}");
    for (const key of Object.keys(en).filter((k) => k.startsWith("prefs.currency.picker."))) {
      expect(prefs, key).toContain(`t("${key}"`);
    }
  });

  it("finds a currency by its Hindi name and still by its English name and code", () => {
    expect(findCurrencies("रुपया", CURRENCY_LIST, names).map((c) => c.code)).toContain("INR");
    expect(findCurrencies("दिरहाम", CURRENCY_LIST, names)[0]?.code).toBe("AED");
    expect(findCurrencies("rupee", CURRENCY_LIST, names)[0]?.code).toBe("INR");
    expect(findCurrencies("aed", CURRENCY_LIST, names)[0]?.code).toBe("AED");
    expect(findCurrencies("rupee", CURRENCY_LIST)[0]?.code).toBe("INR");
  });
});

describe("the Academy's tab title (A05)", () => {
  it("is left to the brand layout, which names it in the person's language", () => {
    expect(read("app/o/[org]/b/[brand]/academy/page.tsx")).not.toMatch(/export const metadata/);
    expect(HI_PAGES.academy).toBe("अकादमी");
  });
});

describe("Hindi wording (A06 to A10)", () => {
  const all = [...Object.values(hi), ...Object.values(HI_PAGES), ...Object.values(HI_GROUPS)].join("\n");

  it("says who is signed in, in a whole sentence (A06)", () => {
    expect(translator("hi-IN")("notfound.switchBody", { email: "a@x.in" })).toBe(
      "यहाँ इस्तेमाल हो रहा अकाउंट अब इस बिज़नेस का सदस्य नहीं है। a@x.in, जो यहाँ साइन इन है, इसका सदस्य है।",
    );
  });

  it("uses one word for each thing and one way of asking (A07)", () => {
    for (const other of ["ब्रैंड", "व्यवसाय", "खाता", "सहेज", "ीजिए", "िए।", "ाएं", "एं\""]) {
      expect(all, other).not.toContain(other);
    }
    expect(HI_PAGES.reviews).toBe("समीक्षाएँ");
    expect(HI_PAGES.alerts).toBe("सूचनाएँ");
    expect(HI_GROUPS.business).toBe("आपका बिज़नेस");
  });

  it("names the Pause page with a noun, like the top bar (A08)", () => {
    expect(HI_PAGES.pauses).toBe("रोक");
  });

  it("keeps Google in Latin letters (A09)", () => {
    expect(HI_PAGES.listing).toBe("Google लिस्टिंग");
  });

  it("calls the device-following theme by the option's own name (A10)", () => {
    expect(en["prefs.theme.body"]).toContain(en["theme.auto"]);
    expect(hi["prefs.theme.body"]).toContain(hi["theme.auto"]);
    expect(hi["prefs.theme.body"]).not.toContain("ऑटो");
  });
});

describe("the pause status on Home (A11)", () => {
  const view = {
    global_pause: false,
    pauses: [
      { scope_type: "department", brand_id: null, scope_key: "analytics" },
      { scope_type: "channel", brand_id: null, scope_key: "instagram" },
    ],
  } as unknown as Parameters<typeof pauseStatus>[0];

  it("is in the person's language when asked, English by default for English sentences", () => {
    expect(pauseStatus(view, "b").label).toBe("Partly paused: 2 pauses");
    expect(pauseStatus(view, "b", "hi-IN").label).toBe("कुछ हिस्सा रुका: 2 रोक");
    const home = read("app/o/[org]/b/[brand]/home/page.tsx");
    expect(home).toContain("pauseStatus(pauses, brand, locale)");
    expect(home).toContain("<span lang={locale}>{status.label}</span>");
  });
});

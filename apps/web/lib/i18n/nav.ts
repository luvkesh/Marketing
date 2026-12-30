/**
 * The menu's words by language (backlog 9.4.1). English labels live in lib/nav.ts, next to
 * each page; the other languages name every page and group here (test/i18n.test.ts checks
 * none is missing). Hindi is drafted by the AI and offered as a preview until a native
 * speaker reviews it (docs/UI_UX_DESIGN_SYSTEM.md, Localization).
 */
import type { NavGroup, NavItem } from "@/lib/nav";

import type { Locale } from "./index";

export const HI_GROUPS: Record<string, string> = {
  plan: "योजना",
  create: "बनाएँ",
  reach: "ग्राहकों तक पहुँचें",
  results: "नतीजे और पैसा",
  business: "आपका बिज़नेस",
  controls: "AI नियंत्रण",
  settings: "सेटिंग्स",
};

export const HI_PAGES: Record<string, string> = {
  home: "होम",
  daily: "द डेली ग्रो",
  approvals: "मंज़ूरियाँ",
  ask: "चीफ़ मो",
  academy: "अकादमी",
  objectives: "लक्ष्य",
  opportunities: "आइडिया",
  strategy: "रणनीति",
  campaigns: "कैंपेन",
  calendar: "कैलेंडर",
  competitors: "प्रतिस्पर्धी",
  festivals: "त्योहार और मौसम",
  "ai-search": "AI सर्च",
  "page-tests": "पेज टेस्ट",
  reviews: "समीक्षाएँ",
  "review-magnet": "रिव्यू मैग्नेट",
  "praise-posts": "तारीफ़ पोस्ट",
  listing: "Google लिस्टिंग",
  "map-grid": "मैप ग्रिड",
  "how-it-works": "यह कैसे काम करता है",
  creators: "क्रिएटर",
  "team-sharing": "टीम के साथ शेयर",
  leads: "संभावित ग्राहक",
  voice: "ग्राहक क्या कहते हैं",
  alerts: "सूचनाएँ",
  schedules: "तय किए गए काम",
  studio: "स्टूडियो",
  videos: "वीडियो मेकर",
  clips: "क्लिप माइन",
  trends: "ट्रेंड",
  radar: "स्पार्क रडार",
  assets: "मीडिया लाइब्रेरी",
  "fan-photos": "फ़ैन फ़ोटो",
  research: "रिसर्च",
  knowledge: "जानकारी",
  website: "वेबसाइट",
  inbox: "इनबॉक्स",
  community: "कमेंट और मैसेज",
  conversations: "कम्युनिटी चर्चाएँ",
  email: "ईमेल",
  whatsapp: "WhatsApp",
  ads: "विज्ञापन",
  contacts: "संपर्क",
  analytics: "नतीजे",
  reports: "सेव की गई रिपोर्ट",
  sales: "बिक्री",
  money: "पैसा",
  "payment-links": "पेमेंट लिंक",
  "tracked-links": "लिंक और बायो पेज",
  quizzes: "क्विज़",
  giveaways: "लकी ड्रॉ",
  budgets: "बजट",
  costs: "लागत",
  company: "कंपनी प्रोफ़ाइल",
  languages: "भाषाएँ और बाज़ार",
  catalog: "प्रोडक्ट",
  audiences: "ग्राहक समूह",
  guidelines: "ब्रांड दिशानिर्देश",
  claims: "मंज़ूर किए गए कथन",
  autonomy: "AI अनुमतियाँ",
  pauses: "रोक",
  policies: "नियम",
  workflows: "समीक्षा के चरण",
  workforce: "AI टीम",
  integrations: "जुड़े हुए अकाउंट",
  team: "टीम",
  preferences: "प्राथमिकताएँ",
  plan: "प्लान और इस्तेमाल",
  export: "एक्सपोर्ट और डिलीट",
  audit: "गतिविधि इतिहास",
};

/**
 * The menu in the person's language. Search keeps finding a page by its English name:
 * that name joins the page's other words.
 */
export function localizeNav(
  items: readonly NavItem[],
  groups: readonly NavGroup[],
  locale: Locale,
): { items: NavItem[]; groups: NavGroup[] } {
  if (locale === "en-IN") return { items: [...items], groups: [...groups] };
  return {
    items: items.map((item) => ({
      ...item,
      label: HI_PAGES[item.segment] ?? item.label,
      aliases: [item.label, ...(item.aliases ?? [])],
    })),
    groups: groups.map((group) => ({ ...group, label: HI_GROUPS[group.id] ?? group.label })),
  };
}

import type { MessageKey } from "./en";

/**
 * Hindi messages (backlog 9.4.1). Drafted by the AI from the English catalogue; a native
 * speaker reviews them before Hindi is offered beyond public pages (docs/UI_UX_DESIGN_SYSTEM.md).
 * Brand and product names are never translated.
 */
export const hi: Record<MessageKey, string> = {
  "unsubscribe.title": "सदस्यता छोड़ें",
  "unsubscribe.invalid.title": "सदस्यता छोड़ने का यह लिंक मान्य नहीं है।",
  "unsubscribe.invalid.body":
    "आपको मिले ईमेल के नीचे दिए गए लिंक का उपयोग करें, या उसी ईमेल का जवाब देकर हटाए जाने का अनुरोध करें।",
  "unsubscribe.this_sender": "इस भेजने वाले",
  "unsubscribe.done.title": "आपकी सदस्यता समाप्त हो गई है",
  "unsubscribe.done.body":
    "{address} पर अब {from} से मार्केटिंग ईमेल नहीं आएगा। जो संदेश पहले से भेजे जा चुके हैं, वे अगले कुछ मिनटों में फिर भी आ सकते हैं।",
  "unsubscribe.ask.title": "{from} की सदस्यता छोड़ें",
  "unsubscribe.ask.body": "क्या {address} पर {from} से मार्केटिंग ईमेल बंद करें?",
  "unsubscribe.ask.submit": "सदस्यता छोड़ें",
  "unsubscribe.ask.pending": "सदस्यता छोड़ी जा रही है…",
  "unsubscribe.error.later": "अभी आपकी सदस्यता समाप्त नहीं हो सकी। कुछ मिनट बाद फिर से कोशिश करें।",
  "theme.label": "थीम",
  "theme.auto": "ऑटो",
  "theme.light": "लाइट",
  "theme.dark": "डार्क",
  "theme.auto.hint": "ऑटो आपके डिवाइस की लाइट या डार्क सेटिंग के अनुसार चलता है।",
  "shell.preferences": "प्राथमिकताएँ",
  "prefs.title": "प्राथमिकताएँ",
  "prefs.description": "ऐप कैसा दिखे और आपको किस भाषा में दिखे, और आपका संगठन किस मुद्रा में काम करता है।",
  "prefs.theme.title": "थीम",
  "prefs.theme.body": "लाइट, डार्क, या ऑटो जो आपके डिवाइस के अनुसार चले। यह इसी ब्राउज़र में सेव होती है और तुरंत बदल जाती है।",
  "prefs.language.title": "भाषा",
  "prefs.language.body":
    "ऐप के मेन्यू की भाषा, और उन पेजों की जिनका अब तक अनुवाद हुआ है। यह इसी ब्राउज़र में सेव होती है। AI आपके ब्रैंड के लिए जो कंटेंट लिखता है, वह ब्रैंड की अपनी भाषाओं में ही रहता है।",
  "prefs.language.field": "भाषा",
  "prefs.language.preview":
    "हिन्दी अभी प्रीव्यू है: इसे AI ने लिखा है और किसी हिन्दी भाषी ने अभी इसकी समीक्षा नहीं की है। मेन्यू और यह पेज हिन्दी में हैं; बाकी पेज अभी अंग्रेज़ी में हैं।",
  "prefs.language.saved": "भाषा सेव हो गई।",
  "prefs.language.invalid": "कोई भाषा चुनें।",
  "prefs.save": "सेव करें",
  "prefs.saving": "सेव हो रहा है…",
  "prefs.currency.title": "मुद्रा",
  "prefs.currency.body":
    "{org} की डिफ़ॉल्ट मुद्रा। नए बजट, विज्ञापन, प्रोडक्ट और खर्च के नियम इसी मुद्रा में शुरू होते हैं। पहले से सेव की गई रकम अपनी ही मुद्रा में रहती है: कुछ भी बदला नहीं जाता।",
  "prefs.currency.field": "डिफ़ॉल्ट मुद्रा",
  "prefs.currency.saved": "डिफ़ॉल्ट मुद्रा अब {currency} है।",
  "prefs.currency.invalid": "कोई मुद्रा चुनें।",
  "prefs.currency.readonly": "{org} {currency} में काम करता है। इसे मालिक और एडमिन बदल सकते हैं।",
  "prefs.two_step.title": "दो-चरण साइन-इन",
  "prefs.two_step.body": "आपका खाता आपके फ़ोन के ऑथेंटिकेटर ऐप (जैसे Google Authenticator या Microsoft Authenticator) के 6 अंकों के कोड से सुरक्षित है। यह सबके लिए चालू है, इसलिए सिर्फ़ चोरी हुए पासवर्ड से कोई अंदर नहीं आ सकता।",
  "prefs.two_step.on_since": "{date} से चालू है। हर साइन-इन पर आपके ऐप का कोड माँगा जाता है।",
  "prefs.two_step.not_set_up": "अगले साइन-इन पर आपसे ऑथेंटिकेटर ऐप सेट करने को कहा जाएगा।",
  "prefs.two_step.sign_out": "साइन आउट करें और सेट करें",
  "prefs.two_step.new_phone.title": "नए फ़ोन पर जा रहे हैं?",
  "prefs.two_step.new_phone.body": "पुराना फ़ोन पास रहते ही इसे रीसेट करें। हम उससे एक बार और कोड माँगेंगे, फिर अगले साइन-इन पर नए फ़ोन के लिए QR कोड दिखेगा।",
  "prefs.two_step.reset": "नए फ़ोन के लिए रीसेट करें",
  "prefs.two_step.resetting": "रीसेट हो रहा है…",
  "prefs.two_step.reset_done": "हो गया। नया फ़ोन सेट करने के लिए साइन आउट करके फिर से साइन इन करें।",
  "prefs.two_step.lost_phone": "फ़ोन खो गया? उसके बिना साइन इन नहीं हो सकता, इसलिए सहायता टीम से संपर्क करें, हम इसे आपके लिए रीसेट कर देंगे।",
  "prefs.country.title": "देश",
  "prefs.country.body":
    "वह देश जहाँ से {org} काम करता है। संख्याएँ उसी देश के तरीके से लिखी जाती हैं, और बिना देश कोड के लिखा फ़ोन नंबर उसी देश का माना जाता है। पहले से सहेजे गए फ़ोन नंबर नहीं बदलते।",
  "prefs.country.example": "एक लाख को {number} लिखा जाता है।",
  "prefs.country.field": "देश",
  "prefs.country.hint": "बिना देश कोड के फ़ोन नंबर को +{code} मिलता है।",
  "prefs.country.hint.unknown": "हमें इस देश का कॉलिंग कोड नहीं पता, इसलिए फ़ोन नंबर देश कोड के साथ लिखें।",
  "prefs.country.saved": "देश अब {country} है।",
  "prefs.country.invalid": "कोई देश चुनें।",
  "prefs.country.readonly": "{org} {country} से काम करता है। इसे मालिक और एडमिन बदल सकते हैं।",
  "locale.en-IN": "English (India)",
  "locale.hi-IN": "हिन्दी (प्रीव्यू)",
};

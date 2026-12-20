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
  "prefs.two_step.body": "अगर किसी को आपका पासवर्ड पता चल जाए, तब भी आपका खाता सुरक्षित रहे। इसे चालू करने पर साइन-इन के समय आपके फ़ोन के ऑथेंटिकेटर ऐप (जैसे Google Authenticator या Microsoft Authenticator) से 6 अंकों का कोड भी माँगा जाएगा।",
  "prefs.two_step.on_since": "{date} से चालू है। हर साइन-इन पर आपके ऐप का कोड माँगा जाता है।",
  "prefs.two_step.on_for_everyone": "चालू है। यहाँ हर कोई अपने ऑथेंटिकेटर ऐप के कोड से साइन इन करता है।",
  "prefs.two_step.needed_for_sensitive": "खर्च की सीमा बढ़ाने, किसी को बड़ी भूमिका देने, या संगठन का डेटा निर्यात या हटाने के लिए मालिकों और एडमिन को इसे चालू रखना होगा।",
  "prefs.two_step.start": "चालू करें",
  "prefs.two_step.starting": "आपका कोड तैयार हो रहा है…",
  "prefs.two_step.scan": "अपना ऑथेंटिकेटर ऐप खोलें, नया खाता जोड़ें, और यह कोड स्कैन करें।",
  "prefs.two_step.qr_alt": "ऑथेंटिकेटर ऐप में आपका खाता जोड़ने के लिए QR कोड",
  "prefs.two_step.type_instead": "स्कैन नहीं हो रहा? यह कुंजी ऐप में टाइप करें:",
  "prefs.two_step.code": "आपके ऐप का कोड",
  "prefs.two_step.code_hint": "आपका ऐप अभी जो 6 अंक दिखा रहा है।",
  "prefs.two_step.confirm": "कोड जाँचें और चालू करें",
  "prefs.two_step.confirming": "जाँच हो रही है…",
  "prefs.two_step.cancel": "रद्द करें",
  "prefs.two_step.turn_off": "बंद करें",
  "prefs.two_step.turning_off": "बंद हो रहा है…",
  "prefs.two_step.turn_off_hint": "बंद करने से पहले आपको अपने कोड के साथ फिर से साइन इन करना होगा।",
  "prefs.two_step.expires": "यह कोड 10 मिनट तक काम करता है। आपका कोड जाँचे जाने तक कुछ नहीं बदलता।",
  "prefs.two_step.code_invalid": "आपका ऐप जो 6 अंक दिखा रहा है, वे टाइप करें।",
  "prefs.two_step.turned_on": "दो-चरण साइन-इन चालू है। अगले साइन-इन पर कोड माँगा जाएगा।",
  "prefs.two_step.turned_off": "दो-चरण साइन-इन बंद है।",
  "locale.en-IN": "English (India)",
  "locale.hi-IN": "हिन्दी (प्रीव्यू)",
};

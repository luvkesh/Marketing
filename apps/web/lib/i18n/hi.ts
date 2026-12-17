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
};

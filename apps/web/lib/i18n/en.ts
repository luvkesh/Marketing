/**
 * English (India) messages: the source catalogue (backlog 9.4.1). Every other catalogue
 * must have exactly these keys (the type checker enforces it). `{name}` marks a value
 * filled in when the message is shown.
 */
export const en = {
  "unsubscribe.title": "Unsubscribe",
  "unsubscribe.invalid.title": "This unsubscribe link is not valid.",
  "unsubscribe.invalid.body":
    "Use the link at the bottom of the email you received, or reply to that email and ask to be removed.",
  "unsubscribe.this_sender": "this sender",
  "unsubscribe.done.title": "You are unsubscribed",
  "unsubscribe.done.body":
    "{address} will not get marketing email from {from} again. Messages already on their way may still arrive in the next few minutes.",
  "unsubscribe.ask.title": "Unsubscribe from {from}",
  "unsubscribe.ask.body": "Stop marketing email from {from} to {address}?",
  "unsubscribe.ask.submit": "Unsubscribe",
  "unsubscribe.ask.pending": "Unsubscribing…",
  "unsubscribe.error.later": "We could not unsubscribe you just now. Try again in a few minutes.",
  "theme.label": "Theme",
  "theme.auto": "System",
  "theme.light": "Light",
  "theme.dark": "Dark",
  "theme.auto.hint": "System follows your device's light or dark setting.",
  "shell.preferences": "Preferences",
  "prefs.title": "Preferences",
  "prefs.description":
    "How the app looks and which language it shows you, and the currency your organization works in.",
  "prefs.theme.title": "Theme",
  "prefs.theme.body": "Light, dark, or auto to follow your device. Saved in this browser, and it changes straight away.",
  "prefs.language.title": "Language",
  "prefs.language.body":
    "The language of the app's menu and of the pages translated so far. Saved in this browser. Content the AI writes for your brand keeps the brand's own languages.",
  "prefs.language.field": "Language",
  "prefs.language.preview":
    "Hindi is a preview: the AI drafted it and a native speaker has not reviewed it yet. The menu and this page are in Hindi; other pages are still in English.",
  "prefs.language.saved": "Language saved.",
  "prefs.language.invalid": "Choose a language.",
  "prefs.save": "Save",
  "prefs.saving": "Saving…",
  "prefs.currency.title": "Currency",
  "prefs.currency.body":
    "The default currency of {org}. New budgets, ads, products and spending rules start in it. Amounts already saved keep their own currency: nothing is converted.",
  "prefs.currency.field": "Default currency",
  "prefs.currency.saved": "The default currency is now {currency}.",
  "prefs.currency.invalid": "Choose a currency.",
  "prefs.currency.readonly": "{org} works in {currency}. Owners and admins can change it.",
  "prefs.country.title": "Country",
  "prefs.country.body":
    "The country {org} works from. Numbers are grouped the way that country writes them, and a phone number written without a country code is taken as one of its numbers. Phone numbers already saved do not change.",
  "prefs.country.example": "One hundred thousand is written {number}.",
  "prefs.country.field": "Country",
  "prefs.country.hint": "A phone number without a country code gets +{code}.",
  "prefs.country.hint.unknown": "We do not know this country's calling code, so write phone numbers with their country code.",
  "prefs.country.saved": "The country is now {country}.",
  "prefs.country.invalid": "Choose a country.",
  "prefs.country.readonly": "{org} works from {country}. Owners and admins can change it.",
  "locale.en-IN": "English (India)",
  "locale.hi-IN": "हिन्दी (Hindi), preview",
} as const;

export type MessageKey = keyof typeof en;

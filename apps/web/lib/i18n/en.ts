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
  "theme.auto": "Auto",
  "theme.light": "Light",
  "theme.dark": "Dark",
  "theme.auto.hint": "Auto follows your device's light or dark setting.",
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
  "prefs.two_step.title": "Two-step sign-in",
  "prefs.two_step.body": "Your account is protected by a 6‑digit code from an authenticator app on your phone, such as Google Authenticator or Microsoft Authenticator. It is on for everyone, so a stolen password alone can't get in.",
  "prefs.two_step.on_since": "On since {date}. Every sign-in asks for a code from your app.",
  "prefs.two_step.not_set_up": "Your next sign-in will ask you to set up an authenticator app.",
  "prefs.two_step.sign_out": "Sign out and set it up",
  "prefs.two_step.new_phone.title": "Moving to a new phone?",
  "prefs.two_step.new_phone.body": "Reset it while you still have your old phone. We'll ask for a code from it once more, then your next sign-in shows a QR code for the new phone.",
  "prefs.two_step.reset": "Reset for a new phone",
  "prefs.two_step.resetting": "Resetting…",
  "prefs.two_step.reset_done": "Done. Sign out and sign in again to set up your new phone.",
  "prefs.two_step.lost_phone": "Lost your phone? You can't sign in without it, so contact support and we'll reset it for you.",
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

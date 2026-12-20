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
  "prefs.two_step.body": "Keep your account safe even if someone learns your password. When it's on, signing in also asks for a 6‑digit code from an authenticator app on your phone, such as Google Authenticator or Microsoft Authenticator.",
  "prefs.two_step.on_since": "On since {date}. Each sign-in asks for a code from your app.",
  "prefs.two_step.on_for_everyone": "On. Everyone here signs in with a code from their authenticator app.",
  "prefs.two_step.needed_for_sensitive": "Owners and admins need it on to raise spending limits, give someone a bigger role, or export or delete the organization's data.",
  "prefs.two_step.start": "Turn on",
  "prefs.two_step.starting": "Getting your code ready…",
  "prefs.two_step.scan": "Open your authenticator app, add an account, and scan this code.",
  "prefs.two_step.qr_alt": "QR code to add your account to an authenticator app",
  "prefs.two_step.type_instead": "Can't scan it? Type this key into the app instead:",
  "prefs.two_step.code": "Code from your app",
  "prefs.two_step.code_hint": "The 6 digits your app shows right now.",
  "prefs.two_step.confirm": "Check code and turn on",
  "prefs.two_step.confirming": "Checking…",
  "prefs.two_step.cancel": "Cancel",
  "prefs.two_step.turn_off": "Turn off",
  "prefs.two_step.turning_off": "Turning off…",
  "prefs.two_step.turn_off_hint": "Turning it off asks you to sign in again with your code first.",
  "prefs.two_step.expires": "This code works for 10 minutes. Nothing changes until your code is checked.",
  "prefs.two_step.code_invalid": "Type the 6 digits your app shows.",
  "prefs.two_step.turned_on": "Two-step sign-in is on. Your next sign-in will ask for a code.",
  "prefs.two_step.turned_off": "Two-step sign-in is off.",
  "locale.en-IN": "English (India)",
  "locale.hi-IN": "हिन्दी (Hindi), preview",
} as const;

export type MessageKey = keyof typeof en;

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
} as const;

export type MessageKey = keyof typeof en;

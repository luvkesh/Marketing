"""Contacts, their consent and the suppression list (backlog 6.5.1, 6.5.2).

A contact is a person a brand may email or message, with the evidence that they agreed to
it. Consent is data, kept as append-only events per channel and purpose; the newest event
by when it happened decides. Unsubscribes, hard bounces, complaints, WhatsApp opt-outs and
manual entries go to the organization's suppression list, kept as keyed hashes of the
address, which every send reads again (P6 ground rules, exit criterion 4).
"""

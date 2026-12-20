"""Tracked UPI payment links and QR codes (backlog EP.1).

A brand names where its UPI payments go (its UPI ID, set by an owner) and makes a link for
each offer, post, message or printed poster. Every link has its own code, which rides in
the payment's note, so a payment can be traced to the link it came from. Links are our own
records and pages: nothing is sent to a payment provider or a platform, so making one is
not an Action Gateway action; sharing one in a post or a message goes through the gateway
with that post or message.
"""

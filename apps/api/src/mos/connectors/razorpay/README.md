# Razorpay (`razorpay`)

Backlog P.1.4. Each business uses its own Razorpay account. So far this is the reading
side only: checking and parsing the webhooks that account sends us (`events.py`). Nothing
here calls Razorpay, so there is no registered connector and no gateway action yet.

## Official documentation (read 2026-12-19)

- Validate webhooks: https://razorpay.com/docs/webhooks/validate-test
  - The signature is in `X-Razorpay-Signature`: HMAC-SHA256 (hex) of the raw request body
    with the webhook's secret. "Do not parse or cast the webhook request body."
  - The same event can arrive more than once; `x-razorpay-event-id` is unique per event.
    Events can arrive out of order.
  - After the secret is changed, retries of older events are still signed with the old
    one (we keep a replaced secret usable for a day).
- QR code events: https://razorpay.com/docs/webhooks/payloads/qr-codes
  - `qr_code.created`, `qr_code.credited`, `qr_code.closed`. `qr_code.credited` contains
    `payment` and `qr_code`; we read `payload.qr_code.entity.id` and, from
    `payload.payment.entity`: `id`, `amount` (paise), `currency`, `status`, `created_at`
    (Unix seconds), `acquirer_data.rrn` and the payer's `email` and `contact` (the sample
    payload has both, e.g. `"contact": "+919000090000"`; re-read 2026-12-22). When given,
    the order names the payer by them, so it reaches their contact page; an address we
    cannot read is left out and the payment still counts.
- Create a QR code: https://razorpay.com/docs/api/qr-codes/create
  - `POST https://api.razorpay.com/v1/payments/qr_codes`, basic auth with the key id and
    secret; `type` `upi_qr` ("on-demand": Razorpay Support turns it on for the account),
    `usage` `multiple_use` or `single_use`, `fixed_amount`, `payment_amount` (paise),
    `notes` (15 pairs, 256 characters each); `close_by` only for `single_use` (two hours
    at most). The answer has `id` (`qr_...`) and `image_url`, not the UPI address.
- Payment link events: https://razorpay.com/docs/webhooks/payloads/payment-links
  (`payment_link.paid` and others). Not used: a Razorpay payment link takes one payment,
  and a poster's QR code takes many, so QR codes are what fits.
- UPI payment links: https://razorpay.com/docs/api/payments/payment-links/create-upi
  (live keys only, 100 paise at least, India, rupees).

## What it does

- `events.valid(secret, body, signature)`: the signature check, on the bytes received.
- `events.parse(body)`: the event's name and, for `qr_code.credited`, the payment. Other
  events are named and ignored by the caller. `mos.paylinks.provider` decides what counts.

## Not done

- Making the QR code at Razorpay from the app. That is an outside change, so it will be a
  gateway action (`ActionRequest`) with the account's keys in the vault and a simulated
  twin first. Until then a person makes the QR code in Razorpay and enters its id.
- Refunds and `qr_code.closed`.

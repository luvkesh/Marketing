# WhatsApp Business Platform (Cloud API)

Backlog 6.6. What is built so far (templates 6.6.1, inbox and replies 6.6.3): the readers and builders for Meta's own payloads
(`parse.py`), which the simulated Cloud API (`mos.connectors.simulated.whatsapp`) answers
with, so the same code reads both. The connector that calls the Cloud API waits for the
owner's WhatsApp Business Account (a system user token in the vault, the phone number id
and the app secret for webhook signatures).

Docs read on 2026-12-15:

- Template management: https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-management
  (list `GET /{version}/{WABA-ID}/message_templates?fields=…`; names are lower-case letters,
  digits and `_`, at most 512, unique per language; only APPROVED, REJECTED or PAUSED
  templates can be edited, and an approved one at most 10 times in 30 days).
- Message Template API reference: https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-account/message-template-api
  (create `POST /{version}/{WABA-ID}/message_templates` with `name`, `language`,
  `category`, `components`; the answer is `id`, `status`, `category`).
- Template components: https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/components
  (header 60, body 1,024, footer 60, at most 10 buttons of 25; the limits in
  `mos.creative.formats`).
- Template status webhook: https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/message_template_status_update/
  (`event` APPROVED, ARCHIVED, UNARCHIVED, DELETED, DISABLED, FLAGGED, IN_APPEAL,
  LIMIT_EXCEEDED, LOCKED, PAUSED, PENDING, REINSTATED, PENDING_DELETION, REJECTED;
  `reason`: ABUSIVE_CONTENT, CATEGORY_NOT_AVAILABLE, INCORRECT_CATEGORY, INVALID_FORMAT,
  NONE, PROMOTIONAL, SCAM, TAG_CONTENT_MISMATCH; read again 2026-12-22 for the plain-words
  reasons in `apps/web/lib/whatsapp.ts`).
- Webhooks: https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview
  and https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint
  (`X-Hub-Signature-256: sha256=<HMAC-SHA256 of the body with the app secret>`; retries for
  up to 7 days, so duplicates happen; no API reads past messages).
- Sending messages: https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages
  (`POST /{phone-number-id}/messages`; the customer service window opens for 24 hours with
  each message the customer sends; outside it only approved templates go).
- Messages webhook: https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages
  (`value.contacts[]` with `profile.name`, `wa_id` and the business-scoped `user_id`;
  `value.messages[]` with `from`, `from_user_id`, `id`, `timestamp` and the type's object;
  `from` and `wa_id` are left out for a customer who uses a username and shares no number,
  so the inbox names such a customer by `user_id`). Read by `parse.inbound`; the twin's
  `messages` sync answers with these bodies until the webhook route is built (6.6.4).
- Message status webhook: https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status
  (`sent`, `delivered`, `read`, `failed`, `played`; the send answer only means accepted).
  Read again on 2026-12-15 for broadcast statuses (`parse.statuses`): each of
  `value.statuses[]` has `id`, `status`, `timestamp`, `recipient_id` (left out of what the
  product keeps), `biz_opaque_callback_data` when the business set it, `errors[]` (`code`,
  `title`, `message`, `error_data.details`) only on `failed`, and `pricing` (`pricing_model`
  `PMP`, `type`, `category`; `billable` is deprecated) on only one of the message's sent or
  delivered/read statuses and never on a failed one. A message delivered and read at once
  has only a `read` status. The pricing page: only a delivered message is charged; `type`
  `regular` is charged, `free_customer_service` is not; categories are lower case there
  (`marketing`). `played` is kept as read; a status word not listed is skipped.

Read on 2026-12-15 for broadcasts (6.6.2):

- Pricing: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing
  (per message since 2025-07-01: only a delivered template message is charged, by the
  template's category and the recipient's country calling code; utility templates inside an
  open customer service window are free; rates change only on 1 January, 1 April, 1 July
  and 1 October; Indian businesses are billed in INR from 2026-01-01 and must move to INR
  by 2026-12-31; the status webhook's `pricing` object has `billable`, `pricing_model`
  `PMP`, `type` and `category`). Meta's rate card file was not readable here; the India
  INR rates in `rates.py` (marketing ₹0.8631, utility ₹0.1150 a delivered message, from
  2026-01-01 and unchanged for the quarter from 2026-10-01) come from two secondary sources
  that agree, to check against Meta's file when the owner's account is connected.
- Messaging limits: https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits
  (unique customers a business may message outside a customer service window in a moving
  24 hours, 250, 2,000, 10,000, 100,000 or unlimited, set per business portfolio and
  shared by all its numbers; read as `whatsapp_business_manager_messaging_limit`, Graph
  v27.0 in the example, `"TIER_250"`; the page does not say how a message past the limit
  is refused).
- WhatsApp Business Account reference: https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account
  (fields `currency`, `name`, `timezone_id`, `whatsapp_business_manager_messaging_limit`
  from `TIER_50` to `TIER_UNLIMITED` or `UNTIERED`; `parse.BUSINESS_FIELDS`).
- Marketing message max price (beta): https://developers.facebook.com/documentation/business-messaging/whatsapp/marketing-messages/pricing.md
  (`bid_amount` is per 1,000 deliveries in the currency's smallest unit, ₹0.87 a delivery
  being `87000`, the unit `rates.py` keeps; only through the Marketing Messages API, and a
  max-price template sent to the Cloud API is refused with 131061, so the product does not
  use it; charges are tied to delivery and the invoice is final).
- Message time-to-live: https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/time-to-live
  (`message_send_ttl_seconds` set on the template: marketing 12 hours to 30 days, utility
  30 seconds to 12 hours, 30 days by default; an undelivered message is dropped when it
  lapses). A broadcast's reservation therefore runs to 30 days after its last batch.
- Error codes: https://developers.facebook.com/documentation/business-messaging/whatsapp/support/error-codes
  (130429 throughput, 131026 undeliverable, 131047 outside the window, 131048 restricted as
  spam, 131049 and 131050 marketing not delivered or stopped by the customer, 131056 too
  many to one customer, 132001 no such approved template in the language, 132015 paused,
  132016 disabled, 190 and 0 the token, 131042 payment).
- Template messages are sent with `POST /{phone-number-id}/messages`, `type` `template`,
  `template.name` and `template.language.code`, one call per message, and
  `biz_opaque_callback_data` (at most 512 characters) returned on the status webhooks
  (`parse.template_message`).

How the product keeps a template's status (`STATUSES` in `parse.py`): APPROVED, FLAGGED
and REINSTATED are `approved` (FLAGGED is a lower quality rating, still sendable);
PENDING, IN_APPEAL and UNARCHIVED `pending`; REJECTED and LIMIT_EXCEEDED `rejected`;
PAUSED and LOCKED `paused`; DISABLED `disabled`; DELETED, PENDING_DELETION and ARCHIVED
`deleted`. Any other word is kept as `paused`, so an unknown status is never sent.

## Opt-out words (2026-12-22)

WhatsApp has no keyword list of its own (unlike SMS carriers); Meta's marketing templates
offer a "Stop promotions" quick reply, and a business must honour an opt-out however it is
asked. `parse.is_stop` records an opt-out for a whole message of STOP, "Stop promotions",
STOP ALL, UNSUBSCRIBE, "opt out" or the usual Hindi words. "Cancel", "End" and "Quit" (SMS
keywords) and a sentence that asks to stop ("Please stop sending me these offers") are
`parse.maybe_stop`: they go to a person, who records the opt-out if that is what was meant,
because a travel customer's "Cancel" is usually about a booking and a permanent opt-out
nobody sees is the worse mistake.


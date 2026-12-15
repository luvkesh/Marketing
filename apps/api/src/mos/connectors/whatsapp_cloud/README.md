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
  `reason`).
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

How the product keeps a template's status (`STATUSES` in `parse.py`): APPROVED, FLAGGED
and REINSTATED are `approved` (FLAGGED is a lower quality rating, still sendable);
PENDING, IN_APPEAL and UNARCHIVED `pending`; REJECTED and LIMIT_EXCEEDED `rejected`;
PAUSED and LOCKED `paused`; DISABLED `disabled`; DELETED, PENDING_DELETION and ARCHIVED
`deleted`. Any other word is kept as `paused`, so an unknown status is never sent.

# Platform notices (email and WhatsApp)

Backlog I.1.3. Notices from the product itself to a customer's team: the daily approval
digest. The owner decided on 2026-12-19 that AutoGrow X sends these from its own sender,
not from each business's accounts.

This is not a brand integration: it has no account row, no sign-in and no vault secret. It
is called only by the connector worker (`mos.integrations.worker.send_notice`) with an
approved `email.approval_digest` action from a redeemed execution token.

## Docs

No new endpoint is used. The one call is Amazon SES API v2 `SendEmail`, exactly as the
Amazon SES connector already calls it; its README (`../amazon_ses/README.md`, docs read
2026-12-17) lists the AWS pages:

- SendEmail (v2): https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_SendEmail.html
  (`FromEmailAddress`, `Destination.ToAddresses`, `Content.Simple.Subject/Body.Text`,
  `ConfigurationSetName`; the answer is `MessageId`; errors `TooManyRequestsException`,
  `LimitExceededException`, `AccountSuspendedException`, `SendingPausedException`,
  `MessageRejected`, `MailFromDomainNotVerifiedException`, `NotFoundException`,
  `BadRequestException`; no idempotency token).

docs.aws.amazon.com could not be read again from the build session on 2026-12-19 (the
host is not reachable there), so the field names were checked against the SES v2 service
model botocore ships: the tests use `botocore.stub.Stubber`, which refuses a parameter or
an answer field the model does not have.

A digest is a notice to a member of the team about their own work, sent because they
asked for it and stopped by turning the schedule off in the app, so it carries no
marketing unsubscribe headers and never goes to a customer.

## What the operator sets up

- A verified sending identity in Amazon SES in the deployment's AWS account (a domain with
  DKIM, SPF and DMARC), out of the SES sandbox.
- `MOS_NOTICE_EMAIL_FROM` (an address at that domain, for example
  `notices@mail.example.com`), `MOS_NOTICE_EMAIL_REGION` (for example `ap-south-1`),
  optionally `MOS_NOTICE_EMAIL_NAME` and `MOS_NOTICE_EMAIL_CONFIGURATION_SET`.
- `ses:SendEmail` on that identity for the connector worker's IAM role.
- `MOS_WEB_URL`: the web app's HTTPS address, which the links in a digest open.

Without `MOS_NOTICE_EMAIL_FROM` nothing is sent in staging and production, and a digest
ends as failed with that reason. Local and CI runs record notices instead of sending.

## WhatsApp (backlog I.1.4)

**Built from the docs and not yet run against Meta.** The owner chose on 2026-12-20 to
build it before Super Grow OS has its own WhatsApp Business number; it stays off (the app
does not offer it) until the settings below are present. The first real send needs a check
of the request against Meta before anyone relies on it.

Docs read 2026-12-20:

- Send messages: https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages
  (`POST https://graph.facebook.com/<version>/<phone number id>/messages`, bearer token,
  `messaging_product: "whatsapp"`, `recipient_type: "individual"`, `to`, `type: "template"`;
  the answer carries `messages[0].id`, and `message_status: "accepted"` only says Meta
  took it: delivery comes later by webhook).
- Template components: https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/components
  (a URL button takes one variable, at the end of its address; at most two URL buttons).
- Sending a template with named parameters:
  https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/marketing-templates/custom-marketing-templates/
  (body parameters `{"type": "text", "parameter_name": …, "text": …}`; the button as
  `{"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": …}]}`).

The message is one template, sent to a number the person typed in themselves with a ticked
yes (`notice_phone`; opt-in is theirs, and removing the number is the off switch). It says
how many requests wait and for which business and brand, never what they are, and its button opens
`<MOS_WEB_URL>/a?to=<org>.<brand>`, which asks for sign-in and holds no right to decide.

The template the operator creates in WhatsApp Manager and Meta must approve:

- Name `approval_digest` (or the name in `MOS_NOTICE_WHATSAPP_TEMPLATE`), category Utility,
  language English (`en`, or the code in `MOS_NOTICE_WHATSAPP_LANGUAGE`), named parameters.
- Body, for example: `Waiting for your approval at {{brand}}: {{count}}.` A template cannot
  switch between "1 request waits" and "3 requests wait", and `count` is often 1, so the
  body puts the number where it reads right either way. `brand` names the business and the
  brand ("T4 Owner Co · Main", at most 60 characters, the business's name shortened first),
  because two businesses can both have a brand called "Main".
- One button "See requests", dynamic address: `https://<the web app>/a?to={{1}}`.

Settings (all three together): `MOS_NOTICE_WHATSAPP_PHONE_NUMBER_ID`,
`MOS_NOTICE_WHATSAPP_TOKEN` (a system user token with `whatsapp_business_messaging`),
and optionally the template name and language above. Local and CI record instead.

Errors use the shared Meta mapping (`mos.connectors.meta_api`): rate limits and transient
faults are retried by the workflow, a refused token or request ends the digest as failed,
and an answer without a message id ends as unknown (never sent twice).

## Not built

Bounce and complaint events for email notices (a configuration set with an event
destination). For WhatsApp: delivery receipts (the platform number has no webhook yet),
a code sent to confirm the number, the staging secret for the token (added when the
number exists), and a real send against Meta.

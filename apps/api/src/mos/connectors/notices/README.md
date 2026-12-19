# Platform notices (email)

Backlog I.1.3. Notices from the product itself to a customer's team: the daily approval
digest. The owner decided on 2026-12-19 that Super Grow OS sends these from its own sender,
not from each business's accounts.

This is not a brand integration: it has no account row, no sign-in and no vault secret. It
is called only by the connector worker (`mos.integrations.worker.send_notice`) with an
approved `notify.approval_digest` action from a redeemed execution token.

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

## Not built

Bounce and complaint events for notices (a configuration set with an event destination),
and WhatsApp (I.1.4).

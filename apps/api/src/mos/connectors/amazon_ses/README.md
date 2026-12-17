# Amazon SES (API v2)

Backlog 6.5.5, the provider the owner chose in OD-12 (Amazon SES in Asia Pacific (Mumbai)
`ap-south-1`). Platform key `amazon_ses`, channel `email`, live realm only. It implements
`EmailSender` (`domain`, `send`) and the sync resource `email_events`; the conformance
kit's `check_email` runs on it (`tests/test_amazon_ses.py`).

## Docs read on 2026-12-17

docs.aws.amazon.com was read through the web fetch tool; exact request and answer field
names were checked against the SES v2 service model botocore ships
(`botocore/data/sesv2/2019-09-27/service-2.json`, botocore 1.44.23), which the tests use
too: `botocore.stub.Stubber` refuses a parameter or an answer field the model does not have.

- SendEmail (v2): https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_SendEmail.html
  (`FromEmailAddress`, `Destination.ToAddresses`, `ReplyToAddresses`,
  `Content.Simple.Subject/Body.Text/Headers`, `EmailTags`, `ConfigurationSetName`,
  `ListManagementOptions`; the answer is `MessageId`; errors `TooManyRequestsException`,
  `LimitExceededException`, `AccountSuspendedException`, `SendingPausedException`,
  `MessageRejected`, `MailFromDomainNotVerifiedException`, `NotFoundException`,
  `BadRequestException`. There is no idempotency token.) Headers: at most 15, names of
  printable ASCII without `:`, values of printable ASCII up to 995 characters. Message
  tag names and values: ASCII letters, digits, `_` and `-`, up to 256.
- ListManagementOptions: https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_ListManagementOptions.html
  and https://docs.aws.amazon.com/ses/latest/dg/sending-email-list-management.html
  (`ContactListName` required, `TopicName`; needs an SES contact list, contacts are made
  for unknown recipients, unsubscribed contacts get a bounce, the link is the
  `{{amazonSESUnsubscribeUrl}}` placeholder).
- One-click unsubscribe with SES: https://aws.amazon.com/blogs/messaging-and-targeting/using-one-click-unsubscribe-with-amazon-ses
  (your own `List-Unsubscribe` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click`
  go in the `Headers` of Simple content, `List-Unsubscribe` first). RFC 8058.
- GetAccount, GetEmailIdentity, GetConfigurationSet: https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_GetAccount.html,
  https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_GetEmailIdentity.html,
  https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_GetConfigurationSet.html
  (`SendingEnabled`, `ProductionAccessEnabled`, `SendQuota.Max24HourSend/MaxSendRate/SentLast24Hours`;
  `IdentityType`, `VerifiedForSendingStatus`, `DkimAttributes.Status/SigningEnabled`,
  `MailFromAttributes.MailFromDomainStatus`, `Tags`; `SendingOptions.SendingEnabled`, `Tags`).
- Event destinations: https://docs.aws.amazon.com/ses/latest/dg/event-destinations-manage.html
  (CloudWatch, Data Firehose, EventBridge, Pinpoint, SNS; event types sends, rendering
  failures, rejects, deliveries, hard bounces, complaints, delivery delays, subscriptions,
  opens, clicks).
- Event record contents and examples: https://docs.aws.amazon.com/ses/latest/dg/event-publishing-retrieving-sns-contents.html,
  https://docs.aws.amazon.com/ses/latest/dg/event-publishing-retrieving-sns-examples.html
  (`eventType`, `mail.messageId/timestamp/tags`, `mail.tags` a map of name to a list of
  values including `ses:configuration-set` and our message tags; `bounce.bounceType`
  `Permanent`, `Transient`, `Undetermined`, `bounceSubType`, `timestamp`;
  `complaint.complaintFeedbackType`, `timestamp`; `delivery.timestamp`; `send` is empty;
  only hard bounces and soft bounces SES stopped retrying are published).
- SNS to SQS: https://docs.aws.amazon.com/sns/latest/dg/sns-large-payload-raw-message-delivery.html
  (without raw delivery the body is the envelope `Type` `Notification` with the record as a
  string in `Message`; with it, the record itself).
- Sending quotas: https://docs.aws.amazon.com/ses/latest/dg/manage-sending-quotas.html and
  https://docs.aws.amazon.com/ses/latest/dg/manage-sending-quotas-errors.html (sandbox
  200 messages per 24 hours and 1 a second, verified recipients only; quotas count
  recipients and are per region; over a quota the call is refused with a throttling error,
  "Daily message quota exceeded" or "Maximum sending rate exceeded"; wait up to 10 minutes).
- Easy DKIM: https://docs.aws.amazon.com/ses/latest/dg/send-email-authentication-dkim-easy.html
  (2048-bit key on every message once DNS is verified; mail may go unsigned while pending).
- Custom MAIL FROM: https://docs.aws.amazon.com/ses/latest/dg/mail-from.html (one MX
  `10 feedback-smtp.ap-south-1.amazonses.com` and TXT `"v=spf1 include:amazonses.com ~all"`
  on the MAIL FROM subdomain; statuses Pending, Success, TemporaryFailure, Failed).
- DMARC: https://docs.aws.amazon.com/ses/latest/dg/send-email-authentication-dmarc.html
  (DMARC passes when SPF via a custom MAIL FROM domain or DKIM aligns; the record is a TXT
  at `_dmarc.<domain>` starting `v=DMARC1`). A domain without its own record falls under
  its organizational domain's (RFC 7489 §6.6.3), so parents are read too.
- Pricing (read 2026-12-14): https://aws.amazon.com/ses/pricing/ (USD 0.10 per 1,000).

## Choices made here

- **The account.** `account_ref` is `<region>:<sending domain>:<configuration set>`, for
  example `ap-south-1:mail.example.com:example-marketing`. SES calls use the AWS
  credentials of the process (its IAM role, the default boto3 chain), so nothing is kept in
  the vault and no agent can reach them. The domain identity and the configuration set
  must both carry the tag `mos-organization=<organization id>`: the connector checks it
  before reading or sending, so in a shared AWS account one organization cannot send as,
  or read the events of, another's domain.
- **Unsubscribe.** The product keeps consent and suppression itself
  (`mos.email.unsubscribe`), so each message carries our own `List-Unsubscribe` (HTTPS)
  and `List-Unsubscribe-Post` headers in `Content.Simple.Headers`.
  `ListManagementOptions` is not used: it needs SES contact lists, a second copy of the
  contacts that would decide on its own who is unsubscribed.
- **No idempotency key.** SES has none. Each message is one `SendEmail` call and its
  outcome is recorded by the engine (`email_message`, unique per contact and campaign).
  The client never retries a send (`total_max_attempts` 1). A message whose request may
  have reached SES (read timeout, dropped connection, server error) is `unknown` and never
  sent again; the batch stops there and the rest are `unsent` (sent later). Its events
  carry its key (`mos-key` tag), so the first delivery, bounce or complaint settles it as
  sent with SES's message id. A request that never left (could not connect) is `unsent`.
- **Quota.** Before each batch `GetAccount` is read: no more messages go than the 24-hour
  quota has left (the rest `unsent`; none left raises a 10-minute wait), one every
  `1 / MaxSendRate` seconds. A throttling error on the first message raises the wait, on a
  later one stops the batch. Account-wide refusals (paused, suspended, MAIL FROM not
  verified, configuration set not found) raise on the first message and stop the batch
  later; `MessageRejected` and `BadRequestException` fail only that message.
- **Sending domain.** `domain()` is ready when SES says the domain is verified for
  sending, Easy DKIM signs with status `SUCCESS`, the custom MAIL FROM domain is
  `SUCCESS` (SPF aligned with the domain, as the product asks for SPF) and DNS has a
  DMARC record for the domain or a parent (SES does not report DMARC; read with
  dnspython).
- **Events.** Configuration set event destination: SNS topic, an SQS queue subscribed to
  it (raw delivery on or off), named like the configuration set, in the same region and
  AWS account. The account's sync (`email_events`, hourly) reads up to 2,000 messages
  (hidden for 15 minutes), turns delivery, bounce (`Undetermined` kept as transient, so it
  does not suppress) and complaint records into `EmailEvent` with an id made from SES's
  message id, the event type and its time, and counts the other kinds (send, reject, open,
  click, delivery delay...) in the stored payload. The payload keeps keys, campaigns,
  kinds and times, never an address. Queue messages are deleted only after the sync is
  stored (`SyncResult.acknowledge`); if that fails they come back and their ids make the
  second time change nothing. A body that is not an SES record is left for the queue's
  dead-letter queue. Events of another organization or configuration set, or without our
  key, are deleted and only counted. The sync window does not apply to a queue.
- **Numbers.** None yet (`metrics` empty): each event is handed over once, so the daily
  counts per campaign the twin reports have to come from the recorded events (follow-up).
  Opens and clicks: messages are plain text with no tracking, so SES reports none.

## Connecting

The profile sets `deployment_access`: the account connects without a sign-in (an
`integration.connect` gateway decision as usual), checked by `verify_connection` (sending
enabled, the identity and configuration set tagged for the organization, the queue found),
in the live realm. Its source is a measurement source of kind `email_provider`
(migration 0094). The account's sync (hourly, and on request) calls `acknowledge` once
its session committed (`integrations.acknowledged`).

## What the owner sets up (nothing is sent before)

1. AWS account and region `ap-south-1`. IAM for the API task (the connect check and a
   sync asked in Studio) and the connectors worker: `ses:GetAccount`,
   `ses:GetEmailIdentity`, `ses:GetConfigurationSet`, `sqs:GetQueueUrl`,
   `sqs:ReceiveMessage`, `sqs:DeleteMessage`; the connectors worker also `ses:SendEmail`
   (on the identity and the configuration set).
2. A domain identity for the sending domain (for example `mail.<brand domain>`), with the
   three Easy DKIM CNAME records, a custom MAIL FROM subdomain (its MX and SPF TXT), and a
   DMARC TXT at `_dmarc.<domain>` (or the parent domain). Tag it
   `mos-organization=<organization id>`.
3. A configuration set (for example `<brand>-marketing`) tagged the same way, with an SNS
   event destination for sends, rejects, deliveries, hard bounces, complaints and delivery
   delays, and an SQS queue named like the configuration set subscribed to that topic
   (with a dead-letter queue as its redrive policy).
4. Production access (out of the sandbox): in the sandbox only verified addresses
   receive mail, 200 a day.
5. Then connect the account in Studio with the account ID
   `ap-south-1:<domain>:<configuration set>`.

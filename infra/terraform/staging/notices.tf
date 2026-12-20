# The product's own notices to a customer's team (the daily approval digest, backlog I.1.3).
# They go out from one address at a domain verified in this account's Amazon SES, sent by
# the connectors worker with its task role (no stored key). Until `notice_email_from` is
# set nothing is sent, and the app does not offer the digest.

locals {
  notices_on = var.notice_email_from != ""
  notice_environment = local.notices_on ? [
    { name = "MOS_NOTICE_EMAIL_FROM", value = var.notice_email_from },
    { name = "MOS_NOTICE_EMAIL_REGION", value = coalesce(var.notice_email_region, var.region) },
  ] : []
}

data "aws_iam_policy_document" "notices" {
  statement {
    sid       = "SendOwnNotices"
    actions   = ["ses:SendEmail"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "ses:FromAddress"
      values   = [var.notice_email_from]
    }
  }
}

resource "aws_iam_role_policy" "notices" {
  count  = local.notices_on ? 1 : 0
  name   = "${var.name}-notices"
  role   = aws_iam_role.connectors.id
  policy = data.aws_iam_policy_document.notices.json
}

# Image and video generation (OD-16, 2026-12-18): Stability AI images on Amazon Bedrock,
# offered only in us-west-2 (Oregon), in-Region, through InvokeModel (AWS model cards for
# stability.sd3-5-large-v1:0 and stability.stable-image-core-v1:1, read 2026-12-18).
#
# The task role may only invoke these models. It is not given aws-marketplace:Subscribe:
# the first call to a third-party model in an account subscribes it and accepts the model's
# end user licence (AWS docs, "Access Amazon Bedrock foundation models", read 2026-12-18),
# so an account administrator makes that first call once after reading the licence.
# Turn generation on with MOS_MEDIA_PROVIDER=bedrock (MOS_MEDIA_BEDROCK_REGION defaults to
# us-west-2) in the API and worker environments.

locals {
  media_region = "us-west-2"
  media_image_models = [
    "stability.sd3-5-large-v1:0",
    "stability.stable-image-core-v1:1",
  ]
}

data "aws_iam_policy_document" "media" {
  statement {
    sid       = "StabilityImages"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel"]
    resources = [for m in local.media_image_models : "arn:aws:bedrock:${local.media_region}::foundation-model/${m}"]
  }
}

resource "aws_iam_role_policy" "api_media" {
  name   = "media"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.media.json
}

# Image and video generation (OD-16, 2026-12-18): Stability AI images on Amazon Bedrock,
# offered only in us-west-2 (Oregon), in-Region, through InvokeModel (AWS model cards for
# stability.sd3-5-large-v1:0 and stability.stable-image-core-v1:1, read 2026-12-18).
#
# The task role may only invoke these models. It is not given aws-marketplace:Subscribe:
# the first call to a third-party model in an account subscribes it and accepts the model's
# end user licence (AWS docs, "Access Amazon Bedrock foundation models", read 2026-12-18),
# so an account administrator makes that first call once after reading the licence.
# Turn generation on with MOS_MEDIA_PROVIDER=bedrock (MOS_MEDIA_BEDROCK_REGION defaults to
# us-west-2) in the API and worker environments, and video with
# MOS_MEDIA_VIDEO_OUTPUT_URI=s3://<media_videos bucket>/videos (output below).
#
# Video: Luma Ray2 (luma.ray-v2:0), us-west-2 in-Region only, through StartAsyncInvoke,
# which needs bedrock:InvokeModel and writes the MP4 to an S3 location in the request (AWS
# model card and boto3 start_async_invoke reference, read 2026-12-18). The agents worker
# copies each video into the uploads bucket and deletes it here; a lifecycle rule removes
# anything left after 7 days.
#
# Edits of a picture the brand keeps (Stability AI Image Services: remove background and
# inpaint, read 2026-12-19): offered only through the US geographic inference profile
# (us.stability.…), called from us-west-2 and served in us-east-1, us-east-2 or us-west-2.
# A profile needs InvokeModel on the profile and on the model in each of its Regions (AWS
# docs, "Prerequisites for inference profiles", read 2026-12-19). Subscribing to one Image
# Service enrols the account in all thirteen; as above, an administrator does that once.

locals {
  media_region = "us-west-2"
  media_image_models = [
    "stability.sd3-5-large-v1:0",
    "stability.stable-image-core-v1:1",
  ]
  media_video_models = ["luma.ray-v2:0"]
  media_edit_models = [
    "stability.stable-image-remove-background-v1:0",
    "stability.stable-image-inpaint-v1:0",
  ]
  media_edit_regions  = ["us-east-1", "us-east-2", "us-west-2"]
  media_edit_profiles = [for m in local.media_edit_models : "arn:aws:bedrock:${local.media_region}:${data.aws_caller_identity.current.account_id}:inference-profile/us.${m}"]
}

provider "aws" {
  alias  = "media"
  region = local.media_region
  default_tags {
    tags = { project = "mos", environment = "staging", managed_by = "terraform" }
  }
}

resource "aws_s3_bucket" "media_videos" {
  provider      = aws.media
  bucket_prefix = "${var.name}-videos-"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "media_videos" {
  provider                = aws.media
  bucket                  = aws_s3_bucket.media_videos.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "media_videos" {
  provider = aws.media
  bucket   = aws_s3_bucket.media_videos.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "media_videos" {
  provider = aws.media
  bucket   = aws_s3_bucket.media_videos.id
  rule {
    id     = "expire-leftovers"
    status = "Enabled"
    filter {}
    expiration {
      days = 7
    }
  }
}

data "aws_iam_policy_document" "media" {
  # Video voice-overs (ADR-037): Amazon Polly generative voices, called in
  # MOS_MEDIA_SPEECH_REGION (default ap-southeast-1). No lexicons are used, so there is no
  # resource to name: "*", limited to that region.
  statement {
    sid       = "PollyVoices"
    effect    = "Allow"
    actions   = ["polly:SynthesizeSpeech"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestedRegion"
      values   = ["ap-southeast-1"]
    }
  }
  statement {
    sid       = "StabilityImages"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel"]
    resources = [for m in local.media_image_models : "arn:aws:bedrock:${local.media_region}::foundation-model/${m}"]
  }
  statement {
    sid       = "StabilityEditProfiles"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel"]
    resources = local.media_edit_profiles
  }
  statement {
    sid       = "StabilityEditModels"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel"]
    resources = flatten([for m in local.media_edit_models : [for r in local.media_edit_regions : "arn:aws:bedrock:${r}::foundation-model/${m}"]])
    condition {
      test     = "StringLike"
      variable = "bedrock:InferenceProfileArn"
      values   = local.media_edit_profiles
    }
  }
  statement {
    sid       = "LumaVideo"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel"]
    resources = [for m in local.media_video_models : "arn:aws:bedrock:${local.media_region}::foundation-model/${m}"]
  }
  statement {
    sid       = "LumaVideoJobs"
    effect    = "Allow"
    actions   = ["bedrock:GetAsyncInvoke"]
    resources = ["arn:aws:bedrock:${local.media_region}:${data.aws_caller_identity.current.account_id}:async-invoke/*"]
  }
  statement {
    sid       = "VideoOutput"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.media_videos.arn}/*"]
  }
  statement {
    sid       = "VideoOutputList"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.media_videos.arn]
  }
}

resource "aws_iam_role_policy" "api_media" {
  name   = "media"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.media.json
}

output "media_video_output_uri" {
  description = "MOS_MEDIA_VIDEO_OUTPUT_URI for the API and the agents worker."
  value       = "s3://${aws_s3_bucket.media_videos.bucket}/videos"
}

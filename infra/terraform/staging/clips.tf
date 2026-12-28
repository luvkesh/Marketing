# Clip Mine (2026-12-28): the words of a business's long video are heard by Amazon Transcribe
# batch jobs in this Region. A job reads the video straight from the uploads bucket
# (MediaFileUri s3://...), with the caller's own S3 and KMS rights, which the app task policy
# already grants (Uploads, UploadsList, UploadsKey in ecs.tf). No output bucket is named, so the
# transcript is kept by the service, read through its TranscriptFileUri and the job deleted
# after reading. Docs read 2026-12-28: API_StartTranscriptionJob, dg/input.html, the
# Transcribe endpoints and quotas page (ap-south-1 offers batch), and the identity-based
# policy examples. Turn it off with MOS_MEDIA_TRANSCRIBE=false.

data "aws_iam_policy_document" "clips" {
  statement {
    sid    = "TranscribeJobs"
    effect = "Allow"
    actions = [
      "transcribe:StartTranscriptionJob",
      "transcribe:GetTranscriptionJob",
      "transcribe:DeleteTranscriptionJob",
    ]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestedRegion"
      values   = [var.region]
    }
  }
}

resource "aws_iam_role_policy" "api_clips" {
  name   = "clips"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.clips.json
}

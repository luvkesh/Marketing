# Explainer and Academy videos (tools/video). The "Videos" workflow builds them on each merge
# to main and uploads them here with the GitHub deploy role; the API reads the manifest and
# hands browsers short-lived links, the same way as uploads (path-style links on
# s3.<region>.amazonaws.com, already allowed by the web app's content security policy).
# Product content for every business, not tenant data, so no KMS key: SSE-S3.

resource "aws_s3_bucket" "guide_videos" {
  bucket_prefix = "${var.name}-guide-videos-"
}

resource "aws_s3_bucket_public_access_block" "guide_videos" {
  bucket                  = aws_s3_bucket.guide_videos.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "guide_videos" {
  bucket = aws_s3_bucket.guide_videos.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "guide_videos" {
  bucket = aws_s3_bucket.guide_videos.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

# Subtitle tracks (<track>) are fetched with CORS; the videos themselves play without it.
resource "aws_s3_bucket_cors_configuration" "guide_videos" {
  bucket = aws_s3_bucket.guide_videos.id
  cors_rule {
    allowed_methods = ["GET", "HEAD"]
    allowed_origins = ["https://${var.domain_name}"]
    allowed_headers = ["*"]
    max_age_seconds = 3600
  }
}

resource "aws_s3_bucket_policy" "guide_videos" {
  bucket = aws_s3_bucket.guide_videos.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "TlsOnly"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.guide_videos.arn, "${aws_s3_bucket.guide_videos.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# The deploy role (made by ../bootstrap) may write here, so the workflow needs no new role.
data "aws_iam_role" "github_deploy" {
  name = "${var.name}-github-deploy"
}

resource "aws_iam_role_policy" "deploy_guide_videos" {
  name = "guide-videos"
  role = data.aws_iam_role.github_deploy.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Sid = "FindBucket", Effect = "Allow", Action = "s3:ListAllMyBuckets", Resource = "*" },
      { Sid = "List", Effect = "Allow", Action = "s3:ListBucket", Resource = aws_s3_bucket.guide_videos.arn },
      {
        Sid      = "Objects"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.guide_videos.arn}/*"
      },
      # The Hindi narration is Amazon Polly's generative voice (tools/video/mosvideo/voice.py).
      # SynthesizeSpeech takes no resource ARN for plain speech, so "*".
      { Sid = "Voice", Effect = "Allow", Action = "polly:SynthesizeSpeech", Resource = "*" },
    ]
  })
}

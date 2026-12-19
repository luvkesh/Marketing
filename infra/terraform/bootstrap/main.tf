# One-time setup, applied by a person with administrator access to the AWS account:
#   terraform -chdir=infra/terraform/bootstrap init
#   terraform -chdir=infra/terraform/bootstrap apply -var state_bucket=<globally-unique-name>
# Creates the Terraform state bucket and the role GitHub Actions assumes (through OIDC, so
# no long-lived AWS keys exist anywhere) to deploy staging.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.75" }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "mos", managed_by = "terraform", stack = "bootstrap" }
  }
}

variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "state_bucket" {
  type        = string
  description = "Globally unique name for the Terraform state bucket."
}

variable "github_repository" {
  type    = string
  default = "luvkesh/Marketing"
}

# GitHub's OIDC subject names the repository either by name or, for newer repositories and
# owners that opted in, by name and immutable id ("repo:<owner>@<owner id>/<repo>@<repo id>:...").
# Both are trusted, so renaming or recreating the repository elsewhere still cannot deploy.
variable "github_owner_id" {
  type    = string
  default = "13031130"
}

variable "github_repository_id" {
  type    = string
  default = "1493829609"
}

locals {
  github_owner = split("/", var.github_repository)[0]
  github_repo  = split("/", var.github_repository)[1]
  github_subjects = {
    for env in ["staging", "staging-infra"] : env => [
      "repo:${var.github_repository}:environment:${env}",
      "repo:${local.github_owner}@${var.github_owner_id}/${local.github_repo}@${var.github_repository_id}:environment:${env}",
    ]
  }
}

variable "name" {
  type    = string
  default = "mos-staging"
}

data "aws_caller_identity" "current" {}

# --- state -----------------------------------------------------------------------------------

resource "aws_s3_bucket" "state" {
  bucket = var.state_bucket
}

resource "aws_s3_bucket_versioning" "state" {
  bucket = aws_s3_bucket.state.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "state" {
  bucket = aws_s3_bucket.state.id
  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "aws:kms" }
    bucket_key_enabled = true
  }
}

resource "aws_s3_bucket_public_access_block" "state" {
  bucket                  = aws_s3_bucket.state.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_policy" "state" {
  bucket = aws_s3_bucket.state.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "TlsOnly"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.state.arn, "${aws_s3_bucket.state.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# --- GitHub Actions deploy role ----------------------------------------------------------------

resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

data "aws_iam_policy_document" "deploy_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    # Only workflow jobs bound to the repository's "staging" environment can deploy.
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = local.github_subjects["staging"]
    }
  }
}

resource "aws_iam_role" "deploy" {
  name                 = "${var.name}-github-deploy"
  assume_role_policy   = data.aws_iam_policy_document.deploy_trust.json
  max_session_duration = 3600
}

locals {
  account = data.aws_caller_identity.current.account_id
  prefix  = "arn:aws:ecs:${var.region}:${local.account}"
}

data "aws_iam_policy_document" "deploy" {
  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    sid = "EcrPush"
    actions = [
      "ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload",
      "ecr:DescribeImages", "ecr:DescribeImageScanFindings", "ecr:InitiateLayerUpload",
      "ecr:PutImage", "ecr:UploadLayerPart", "ecr:StartImageScan",
    ]
    resources = ["arn:aws:ecr:${var.region}:${local.account}:repository/${var.name}/*"]
  }
  statement {
    sid       = "EcsDeploy"
    actions   = ["ecs:DescribeServices", "ecs:UpdateService", "ecs:DescribeTasks", "ecs:RunTask"]
    resources = ["${local.prefix}:service/${var.name}/*", "${local.prefix}:task/${var.name}/*", "${local.prefix}:task-definition/${var.name}-*"]
  }
  statement {
    sid       = "EcsTaskDefinitions"
    actions   = ["ecs:DescribeTaskDefinition", "ecs:RegisterTaskDefinition"]
    resources = ["*"] # these actions do not support resource-level permissions
  }
  statement {
    sid       = "PassTaskRoles"
    actions   = ["iam:PassRole"]
    resources = ["arn:aws:iam::${local.account}:role/${var.name}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com"]
    }
  }
  statement {
    sid       = "FindNetwork"
    actions   = ["ec2:DescribeSubnets", "ec2:DescribeSecurityGroups"]
    resources = ["*"] # describe actions do not support resource-level permissions
  }
  statement {
    sid       = "ReadTaskLogs"
    actions   = ["logs:GetLogEvents", "logs:FilterLogEvents"]
    resources = ["arn:aws:logs:${var.region}:${local.account}:log-group:/${var.name}/*"]
  }
}

resource "aws_iam_role_policy" "deploy" {
  name   = "deploy"
  role   = aws_iam_role.deploy.id
  policy = data.aws_iam_policy_document.deploy.json
}

# --- GitHub Actions infrastructure role ---------------------------------------------------------
# Applies infra/terraform/staging from the "Apply staging infrastructure" workflow, so nobody
# needs AWS keys on a laptop. Terraform creates IAM roles, KMS keys and a VPC, so this role is
# an administrator; only jobs bound to the repository's "staging-infra" environment can take
# it. Give that environment a required reviewer, so that every apply waits for a person.
data "aws_iam_policy_document" "infra_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = local.github_subjects["staging-infra"]
    }
  }
}

resource "aws_iam_role" "infra" {
  name                 = "${var.name}-github-infra"
  assume_role_policy   = data.aws_iam_policy_document.infra_trust.json
  max_session_duration = 7200 # a first apply (RDS, ElastiCache) takes about 30 minutes
}

resource "aws_iam_role_policy_attachment" "infra" {
  role       = aws_iam_role.infra.name
  policy_arn = "arn:aws:iam::aws:policy/AdministratorAccess"
}

output "state_bucket" {
  value = aws_s3_bucket.state.bucket
}

output "deploy_role_arn" {
  description = "Set as the AWS_DEPLOY_ROLE_ARN variable of the repository's staging environment."
  value       = aws_iam_role.deploy.arn
}

output "infra_role_arn" {
  description = "Set as the AWS_INFRA_ROLE_ARN variable of the repository's staging-infra environment."
  value       = aws_iam_role.infra.arn
}

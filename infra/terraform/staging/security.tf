# --- encryption ------------------------------------------------------------------------------

resource "aws_kms_key" "main" {
  description         = "${var.name}: database, cache, uploads, secrets and logs"
  enable_key_rotation = true
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AccountAdministers"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid       = "CloudWatchLogs"
        Effect    = "Allow"
        Principal = { Service = "logs.${var.region}.amazonaws.com" }
        Action    = ["kms:Encrypt*", "kms:Decrypt*", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
        Resource  = "*"
        Condition = {
          ArnLike = {
            "kms:EncryptionContext:aws:logs:arn" = "arn:aws:logs:${var.region}:${data.aws_caller_identity.current.account_id}:log-group:/${var.name}/*"
          }
        }
      },
    ]
  })
}

resource "aws_kms_alias" "main" {
  name          = "alias/${var.name}"
  target_key_id = aws_kms_key.main.key_id
}

# The credential vault's own key (mos.vault, ADR-021). Its policy lets the account manage
# the key but not use it: only principals named here can wrap or unwrap data keys, whatever
# their IAM policies say. The API may only wrap (it stores sign-ins and never reads them
# back). Only the connector worker's role may unwrap them.
resource "aws_kms_key" "vault" {
  description             = "${var.name}: integration credentials (vault data keys)"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AccountManagesNotUses"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root" }
        Action = [
          "kms:Create*", "kms:Describe*", "kms:Enable*", "kms:List*", "kms:Put*", "kms:Update*",
          "kms:Revoke*", "kms:Disable*", "kms:Get*", "kms:Delete*", "kms:TagResource",
          "kms:UntagResource", "kms:ScheduleKeyDeletion", "kms:CancelKeyDeletion",
          "kms:RotateKeyOnDemand",
        ]
        Resource = "*"
      },
      {
        Sid       = "ApiWrapsNewCredentials"
        Effect    = "Allow"
        Principal = { AWS = aws_iam_role.api.arn }
        Action    = "kms:GenerateDataKey"
        Resource  = "*"
        Condition = {
          StringEquals = { "kms:EncryptionContext:purpose" = "integration_credential" }
          Null = {
            "kms:EncryptionContext:organization_id" = "false"
            "kms:EncryptionContext:credential_id"   = "false"
          }
        }
      },
      {
        Sid       = "ConnectorWorkerOpensCredentials"
        Effect    = "Allow"
        Principal = { AWS = aws_iam_role.connectors.arn }
        # Decrypt to open a sign-in; GenerateDataKey to seal a refreshed one.
        Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource = "*"
        Condition = {
          StringEquals = { "kms:EncryptionContext:purpose" = "integration_credential" }
          Null = {
            "kms:EncryptionContext:organization_id" = "false"
            "kms:EncryptionContext:credential_id"   = "false"
          }
        }
      },
      {
        # Keys we make ourselves (ADR-023): a brand's ingestion key, which the API opens to
        # check a signed request, and the organization's customer reference key, which it
        # opens to hash a customer. Only data keys whose context names these purposes.
        Sid       = "ApiSealsAndOpensItsOwnKeys"
        Effect    = "Allow"
        Principal = { AWS = aws_iam_role.api.arn }
        Action    = ["kms:GenerateDataKey", "kms:Decrypt"]
        Resource  = "*"
        Condition = {
          StringEquals = { "kms:EncryptionContext:purpose" = ["ingestion_key", "customer_ref_key"] }
          Null = {
            "kms:EncryptionContext:organization_id" = "false"
            "kms:EncryptionContext:secret_id"       = "false"
          }
        }
      },
    ]
  })
}

resource "aws_kms_alias" "vault" {
  name          = "alias/${var.name}-vault"
  target_key_id = aws_kms_key.vault.key_id
}

# --- network access: each tier accepts traffic only from the tier that calls it ----------------

resource "aws_security_group" "alb" {
  name        = "${var.name}-alb"
  description = "Public HTTPS to the web app"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "alb_https" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_ingress_rule" "alb_http" {
  security_group_id = aws_security_group.alb.id
  description       = "Redirected to HTTPS"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_egress_rule" "alb_to_web" {
  security_group_id            = aws_security_group.alb.id
  referenced_security_group_id = aws_security_group.web.id
  ip_protocol                  = "tcp"
  from_port                    = 3000
  to_port                      = 3000
}

resource "aws_security_group" "web" {
  name        = "${var.name}-web"
  description = "Web app tasks"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "web_from_alb" {
  security_group_id            = aws_security_group.web.id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = 3000
  to_port                      = 3000
}

resource "aws_security_group" "api" {
  name        = "${var.name}-api"
  description = "API tasks (not reachable from the internet)"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "api_from_web" {
  security_group_id            = aws_security_group.api.id
  referenced_security_group_id = aws_security_group.web.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

resource "aws_security_group" "clamav" {
  name        = "${var.name}-clamav"
  description = "Malware scanner"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "clamav_from_api" {
  security_group_id            = aws_security_group.clamav.id
  referenced_security_group_id = aws_security_group.api.id
  ip_protocol                  = "tcp"
  from_port                    = 3310
  to_port                      = 3310
}

resource "aws_security_group" "db" {
  name        = "${var.name}-db"
  description = "Postgres"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "db_from_api" {
  security_group_id            = aws_security_group.db.id
  referenced_security_group_id = aws_security_group.api.id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_security_group" "redis" {
  name        = "${var.name}-redis"
  description = "Redis"
  vpc_id      = aws_vpc.main.id
}

resource "aws_vpc_security_group_ingress_rule" "redis_from_api" {
  security_group_id            = aws_security_group.redis.id
  referenced_security_group_id = aws_security_group.api.id
  ip_protocol                  = "tcp"
  from_port                    = 6379
  to_port                      = 6379
}

# Tasks call AWS APIs, the login provider and package registries over HTTPS, and each other.
resource "aws_vpc_security_group_egress_rule" "tasks_https" {
  for_each          = { web = aws_security_group.web.id, api = aws_security_group.api.id, clamav = aws_security_group.clamav.id }
  security_group_id = each.value
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

# Temporal Cloud's API-key endpoint listens on 7233. The workers and the relay run in the api
# security group.
resource "aws_vpc_security_group_egress_rule" "api_temporal" {
  security_group_id = aws_security_group.api.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 7233
  to_port           = 7233
}

resource "aws_vpc_security_group_egress_rule" "web_to_api" {
  security_group_id            = aws_security_group.web.id
  referenced_security_group_id = aws_security_group.api.id
  ip_protocol                  = "tcp"
  from_port                    = 8000
  to_port                      = 8000
}

resource "aws_vpc_security_group_egress_rule" "api_to" {
  for_each = {
    db     = { sg = aws_security_group.db.id, port = 5432 }
    redis  = { sg = aws_security_group.redis.id, port = 6379 }
    clamav = { sg = aws_security_group.clamav.id, port = 3310 }
  }
  security_group_id            = aws_security_group.api.id
  referenced_security_group_id = each.value.sg
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

# ClamAV refreshes its signatures over HTTP from the official mirror.
resource "aws_vpc_security_group_egress_rule" "clamav_http" {
  security_group_id = aws_security_group.clamav.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

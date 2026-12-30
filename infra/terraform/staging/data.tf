# --- Postgres 16 (pgvector is available on RDS) ---------------------------------------------

resource "aws_db_subnet_group" "main" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_db_parameter_group" "main" {
  name   = var.name
  family = "postgres16"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "500"
  }
}

resource "random_password" "db_owner" {
  length  = 40
  special = false
}

resource "random_password" "db_app" {
  length  = 40
  special = false
}

# Narrow login roles (db-bootstrap --role <name>): outbox relay, organization purge,
# platform admin API, audit chain check. Each can do only its own job.
resource "random_password" "db_role" {
  for_each = toset(["relay", "purge", "platform", "auditor"])
  length   = 40
  special  = false
}

resource "aws_db_instance" "main" {
  identifier                          = var.name
  engine                              = "postgres"
  engine_version                      = "16"
  instance_class                      = var.db_instance_class
  apply_immediately                   = true
  allocated_storage                   = 20
  max_allocated_storage               = 100
  storage_type                        = "gp3"
  storage_encrypted                   = true
  kms_key_id                          = aws_kms_key.main.arn
  db_name                             = "mos"
  username                            = "mos"
  password                            = random_password.db_owner.result
  db_subnet_group_name                = aws_db_subnet_group.main.name
  parameter_group_name                = aws_db_parameter_group.main.name
  vpc_security_group_ids              = [aws_security_group.db.id]
  publicly_accessible                 = false
  multi_az                            = false
  backup_retention_period             = 7
  copy_tags_to_snapshot               = true
  deletion_protection                 = true
  skip_final_snapshot                 = false
  final_snapshot_identifier           = "${var.name}-final"
  auto_minor_version_upgrade          = true
  performance_insights_enabled        = true
  performance_insights_kms_key_id     = aws_kms_key.main.arn
  enabled_cloudwatch_logs_exports     = ["postgresql"]
  iam_database_authentication_enabled = false
}

# --- Redis (TLS, auth token) -----------------------------------------------------------------

resource "aws_elasticache_subnet_group" "main" {
  name       = var.name
  subnet_ids = aws_subnet.private[*].id
}

resource "random_password" "redis" {
  length  = 48
  special = false
}

resource "aws_elasticache_replication_group" "main" {
  replication_group_id       = var.name
  description                = "${var.name} cache and rate limits"
  engine                     = "redis"
  engine_version             = "7.1"
  node_type                  = var.redis_node_type
  num_cache_clusters         = 1
  port                       = 6379
  subnet_group_name          = aws_elasticache_subnet_group.main.name
  security_group_ids         = [aws_security_group.redis.id]
  at_rest_encryption_enabled = true
  kms_key_id                 = aws_kms_key.main.arn
  transit_encryption_enabled = true
  auth_token                 = random_password.redis.result
  automatic_failover_enabled = false
}

# --- uploads bucket --------------------------------------------------------------------------

resource "aws_s3_bucket" "uploads" {
  bucket_prefix = "${var.name}-uploads-"
}

resource "aws_s3_bucket_public_access_block" "uploads" {
  bucket                  = aws_s3_bucket.uploads.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_versioning" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.main.arn
    }
    bucket_key_enabled = true
  }
}

# Browsers upload straight to the bucket with the API's presigned POST, from the web origin only.
resource "aws_s3_bucket_cors_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  cors_rule {
    allowed_methods = ["POST"]
    allowed_origins = ["https://${var.domain_name}"]
    allowed_headers = ["*"]
    max_age_seconds = 600
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  rule {
    id     = "tidy"
    status = "Enabled"
    filter {}
    abort_incomplete_multipart_upload { days_after_initiation = 1 }
    noncurrent_version_expiration { noncurrent_days = 30 }
  }
  # Organization data exports (backlog 1.7.2) are downloadable for 7 days; the files go a day
  # later. Where rules overlap, S3 honours the shorter expiration (S3 User Guide, "How Amazon
  # S3 handles conflicts in lifecycle configurations", read 2026-12-13).
  rule {
    id     = "data-exports"
    status = "Enabled"
    filter { prefix = "exports/" }
    expiration { days = 8 }
    noncurrent_version_expiration { noncurrent_days = 1 }
  }
  # An erased customer's proof copy (First Hello part 4, owner 2026-12-30) is kept for a
  # year; the app stops offering it after 365 days and the file goes a day later.
  rule {
    id     = "erasure-proofs"
    status = "Enabled"
    filter { prefix = "erasure-proofs/" }
    expiration { days = 366 }
    noncurrent_version_expiration { noncurrent_days = 1 }
  }
}

resource "aws_s3_bucket_policy" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "TlsOnly"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.uploads.arn, "${aws_s3_bucket.uploads.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# --- secrets (values live only in Secrets Manager and the encrypted state) ---------------------

resource "random_password" "session" {
  length  = 64
  special = false
}

resource "random_password" "execution_token" {
  length  = 64
  special = false
}

# Never rotated: suppressed addresses are kept only as hashes under this key.
resource "random_password" "contact_hash" {
  length  = 64
  special = false
  lifecycle {
    prevent_destroy = true
  }
}

# Never rotated either: it keys the hashes that tie a stored platform sign-in to the person
# at the platform, so that a shared grant is never revoked by mistake.
resource "random_password" "sign_in_subject" {
  length  = 64
  special = false
  lifecycle {
    prevent_destroy = true
  }
}

locals {
  db_host = aws_db_instance.main.address
  role_secrets = merge(
    { for r, p in random_password.db_role : "${r}-db-password" => p.result },
    { for r, p in random_password.db_role : "${r}-database-url" => "postgresql+asyncpg://mos_${r}_user:${p.result}@${local.db_host}:5432/mos?ssl=require" },
  )
  # Optional keys of the AI search check. Only whether each is set is made known (a secret
  # cannot be empty, and for_each needs names that are not sensitive), never its value.
  ai_search_keys = {
    "openai-api-key"     = var.openai_api_key
    "gemini-api-key"     = var.gemini_api_key
    "perplexity-api-key" = var.perplexity_api_key
    "deepseek-api-key"   = var.deepseek_api_key
    # Map Grid (mos.map_grid): Google Maps Platform key with Places API (New) on.
    "google-places-api-key" = var.google_places_api_key
  }
  ai_search_key_names = [for k, v in local.ai_search_keys : k if nonsensitive(v != "")]
  secrets = merge(local.role_secrets, { for k in local.ai_search_key_names : k => local.ai_search_keys[k] }, {
    # Supplied by you (TF_VAR_*), not generated.
    "temporal-api-key"       = var.temporal_api_key
    "anthropic-api-key"      = var.anthropic_api_key
    "workos-api-key"         = var.workos_api_key
    "database-url"           = "postgresql+asyncpg://mos_app_user:${random_password.db_app.result}@${local.db_host}:5432/mos?ssl=require"
    "migration-database-url" = "postgresql+asyncpg://mos:${random_password.db_owner.result}@${local.db_host}:5432/mos?ssl=require"
    "app-db-password"        = random_password.db_app.result
    "redis-url"              = "rediss://:${random_password.redis.result}@${aws_elasticache_replication_group.main.primary_endpoint_address}:6379/0"
    "session-secret"         = random_password.session.result
    "execution-token-secret" = random_password.execution_token.result
    "contact-hash-key"       = random_password.contact_hash.result
    "sign-in-subject-key"    = random_password.sign_in_subject.result
    }, local.gemini_on ? { "media-gemini-api-key" = var.media_gemini_api_key } : {},
    local.higgsfield_on ? { "media-higgsfield-api-key" = var.media_higgsfield_api_key } : {},
    local.elevenlabs_on ? { "media-elevenlabs-api-key" = var.media_elevenlabs_api_key } : {},
    local.google_sign_in ? { "google-oauth-client-secret" = var.google_oauth_client_secret } : {},
    local.meta_sign_in ? { "meta-app-secret" = var.meta_app_secret } : {},
    local.meta_webhook ? { "meta-webhook-verify-token" = var.meta_webhook_verify_token } : {}
  )
}

# for_each needs keys that are not sensitive, so the names are listed on their own.
locals {
  # The two-step sign-in card is shown once a WorkOS API key is given (only whether one is
  # given is used here, never the key).
  two_step = nonsensitive(var.workos_api_key != "")
  # The own sign-in screens need the same key (the web app calls the WorkOS API with it).
  own_sign_in = var.sign_in_mode == "own" && local.two_step
}

locals {
  secret_names = toset(concat(
    ["database-url", "migration-database-url", "app-db-password", "redis-url", "session-secret",
      "execution-token-secret", "contact-hash-key", "sign-in-subject-key", "temporal-api-key",
    "anthropic-api-key"],
    # Only once you supply one: Secrets Manager refuses an empty value.
    local.two_step ? ["workos-api-key"] : [],
    flatten([for r in ["relay", "purge", "platform", "auditor"] : ["${r}-db-password", "${r}-database-url"]]),
    local.gemini_on ? ["media-gemini-api-key"] : [],
    local.higgsfield_on ? ["media-higgsfield-api-key"] : [],
    local.elevenlabs_on ? ["media-elevenlabs-api-key"] : [],
    local.google_sign_in ? ["google-oauth-client-secret"] : [],
    local.meta_sign_in ? ["meta-app-secret"] : [],
    local.meta_webhook ? ["meta-webhook-verify-token"] : [],
    local.ai_search_key_names,
  ))
  # Whether a key is set is not itself secret; for_each and count need it in the clear.
  gemini_on     = nonsensitive(var.media_gemini_api_key != "")
  higgsfield_on = nonsensitive(var.media_higgsfield_api_key != "")
  elevenlabs_on = nonsensitive(var.media_elevenlabs_api_key != "")
  # Platform sign-in opens only with both halves of a provider's client.
  google_sign_in = var.google_oauth_client_id != "" && nonsensitive(var.google_oauth_client_secret != "")
  meta_sign_in   = var.meta_app_id != "" && nonsensitive(var.meta_app_secret != "")
  # Meta's webhook (comments and private messages at once) needs the app secret too: it
  # checks each delivery's signature with it.
  meta_webhook = local.meta_sign_in && nonsensitive(var.meta_webhook_verify_token != "")
}

# One secret holds every value as a JSON key: Secrets Manager charges per secret, and the one
# execution role read all of them anyway. Tasks name a key with "<arn>:<key>::" (local.secret).
resource "aws_secretsmanager_secret" "bundle" {
  name       = "${var.name}/app"
  kms_key_id = aws_kms_key.main.arn
}

resource "aws_secretsmanager_secret_version" "bundle" {
  secret_id     = aws_secretsmanager_secret.bundle.id
  secret_string = jsonencode({ for k in local.secret_names : k => local.secrets[k] })
}

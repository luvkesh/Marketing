resource "aws_ecs_cluster" "main" {
  name = var.name
  # Container Insights adds paid CloudWatch metrics per task; the free ECS CPU and memory
  # charts stay. Turned off to save cost before launch (owner, 2026-12-28).
  setting {
    name  = "containerInsights"
    value = var.container_insights ? "enabled" : "disabled"
  }
  service_connect_defaults {
    namespace = aws_service_discovery_http_namespace.main.arn
  }
}

resource "aws_ecs_cluster_capacity_providers" "main" {
  cluster_name       = aws_ecs_cluster.main.name
  capacity_providers = ["FARGATE", "FARGATE_SPOT"]
}

# Services find each other by name (api, clamav) through ECS Service Connect.
resource "aws_service_discovery_http_namespace" "main" {
  name = "${var.name}.internal"
}

resource "aws_cloudwatch_log_group" "service" {
  for_each          = toset(["api", "web", "clamav", "migrate", "orchestration", "connectors", "agents", "relay"])
  name              = "/${var.name}/${each.key}"
  retention_in_days = 30
  kms_key_id        = aws_kms_key.main.arn
}

# --- roles -----------------------------------------------------------------------------------

data "aws_iam_policy_document" "ecs_tasks_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "execution" {
  name               = "${var.name}-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "execution_secrets" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = "secretsmanager:GetSecretValue", Resource = aws_secretsmanager_secret.bundle.arn },
      { Effect = "Allow", Action = "kms:Decrypt", Resource = aws_kms_key.main.arn },
    ]
  })
}

resource "aws_iam_role" "api" {
  name               = "${var.name}-api"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

locals {
  claude_backup_profile = "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/global.anthropic.claude-opus-5-5"
}

resource "aws_iam_role_policy" "api" {
  role   = aws_iam_role.api.id
  policy = local.app_task_policy
}

locals {
  app_task_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "Uploads"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource = "${aws_s3_bucket.uploads.arn}/*"
      },
      { Sid = "UploadsList", Effect = "Allow", Action = "s3:ListBucket", Resource = aws_s3_bucket.uploads.arn },
      # Explainer and Academy videos: read only (guide_videos.tf).
      { Sid = "GuideVideos", Effect = "Allow", Action = "s3:GetObject", Resource = "${aws_s3_bucket.guide_videos.arn}/*" },
      {
        Sid      = "UploadsKey"
        Effect   = "Allow"
        Action   = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource = aws_kms_key.main.arn
      },
      {
        Sid      = "Embeddings"
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = "arn:aws:bedrock:${var.region}::foundation-model/cohere.embed-multilingual-v3"
      },
      # The model gateway's backup route: Claude Opus 5.5 through the global cross-Region
      # inference profile (AWS docs, "Global cross-Region inference", read 2026-12-14).
      {
        Sid       = "ClaudeBackupProfile"
        Effect    = "Allow"
        Action    = "bedrock:InvokeModel"
        Resource  = local.claude_backup_profile
        Condition = { StringEquals = { "aws:RequestedRegion" = var.region } }
      },
      {
        Sid      = "ClaudeBackupRegionalModel"
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = "arn:aws:bedrock:${var.region}::foundation-model/anthropic.claude-opus-5-5"
        Condition = { StringEquals = {
          "aws:RequestedRegion"         = var.region
          "bedrock:InferenceProfileArn" = local.claude_backup_profile
        } }
      },
      {
        Sid      = "ClaudeBackupGlobalModel"
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel"
        Resource = "arn:aws:bedrock:::foundation-model/anthropic.claude-opus-5-5"
        Condition = { StringEquals = {
          "aws:RequestedRegion"         = "unspecified"
          "bedrock:InferenceProfileArn" = local.claude_backup_profile
        } }
      },
    ]
  })
}

# The connector worker: the API's permissions, and it alone may unwrap stored platform
# sign-ins (granted in the vault key's policy, security.tf).
resource "aws_iam_role" "connectors" {
  name               = "${var.name}-connectors"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

resource "aws_iam_role_policy" "connectors" {
  role   = aws_iam_role.connectors.id
  policy = local.app_task_policy
}

resource "aws_iam_role" "web" {
  name               = "${var.name}-web"
  assume_role_policy = data.aws_iam_policy_document.ecs_tasks_trust.json
}

# --- task definitions ------------------------------------------------------------------------

locals {
  api_image = "${aws_ecr_repository.app["api"].repository_url}:${var.image_tag}"
  web_image = "${aws_ecr_repository.app["web"].repository_url}:${var.image_tag}"
  # Every secret is a key of one Secrets Manager secret (ECS reads one key: "<arn>:<key>::").
  secret = { for k in local.secret_names : k => "${aws_secretsmanager_secret.bundle.arn}:${k}::" }
  logs = { for k, g in aws_cloudwatch_log_group.service : k => {
    logDriver = "awslogs"
    options   = { "awslogs-group" = g.name, "awslogs-region" = var.region, "awslogs-stream-prefix" = k }
  } }
  api_environment = concat([
    { name = "MOS_ENVIRONMENT", value = "staging" },
    { name = "MOS_AUTH_ISSUER", value = var.oidc_issuer },
    { name = "MOS_AUTH_AUDIENCE", value = var.oidc_audience },
    # Platform admin (/admin): with its own sign-in client, the same audience as the product
    # (WorkOS gives every client the environment's); otherwise the API's default, which no
    # WorkOS token carries, so nobody gets in.
    { name = "MOS_ADMIN_AUDIENCE", value = var.admin_oidc_client_id != "" ? var.oidc_audience : "mos-admin" },
    { name = "MOS_ADMIN_CLIENT_IDS", value = jsonencode(var.admin_oidc_client_id != "" ? [var.admin_oidc_client_id] : []) },
    { name = "MOS_PLATFORM_ADMIN_SUBJECTS", value = jsonencode(var.platform_admin_subjects) },
    { name = "MOS_STEP_UP_PROVIDER_REQUIRES_MFA", value = tostring(var.step_up_provider_requires_mfa) },
    # Two-step sign-in card (mos.iam.two_step): shown once a WorkOS API key is given.
    { name = "MOS_TWO_STEP_PROVIDER", value = local.two_step ? "workos" : "none" },
    # Company sign-in (SSO) in the sign-in pop-up (mos.iam.company_sign_in): the same key
    # reads WorkOS organizations and their SSO connections.
    { name = "MOS_COMPANY_SIGN_IN_PROVIDER", value = local.two_step ? "workos" : "none" },
    { name = "MOS_S3_BUCKET", value = aws_s3_bucket.uploads.bucket },
    { name = "MOS_GUIDE_VIDEOS_BUCKET", value = aws_s3_bucket.guide_videos.bucket },
    { name = "MOS_S3_REGION", value = var.region },
    { name = "MOS_AV_SCANNER", value = "clamd" },
    { name = "MOS_CLAMD_HOST", value = "clamav" },
    { name = "MOS_CLAMD_PORT", value = "3310" },
    { name = "MOS_EMBEDDING_PROVIDER", value = "bedrock_cohere" },
    { name = "MOS_BEDROCK_REGION", value = var.region },
    { name = "MOS_VAULT_PROVIDER", value = "aws_kms" },
    { name = "MOS_VAULT_KMS_KEY_ID", value = aws_kms_key.vault.arn },
    { name = "MOS_VAULT_KMS_REGION", value = var.region },
    # Platform sign-in returns to the web app; register this URL with each provider.
    { name = "MOS_OAUTH_REDIRECT_URL", value = "https://${var.domain_name}/integrations/callback" },
    # Every email links to the web app's unsubscribe page (RFC 8058 one-click as well).
    { name = "MOS_UNSUBSCRIBE_URL", value = "https://${var.domain_name}/unsubscribe" },
    # Links in the product's own notices to a team (the daily approval digest) open here.
    { name = "MOS_WEB_URL", value = "https://${var.domain_name}" },
    { name = "MOS_PAYMENT_PAGE_URL", value = "https://${var.domain_name}/pay" },
    # Temporal Cloud (OD-09): TLS with the namespace's API key.
    { name = "MOS_TEMPORAL_ADDRESS", value = var.temporal_address },
    { name = "MOS_TEMPORAL_NAMESPACE", value = var.temporal_namespace },
    { name = "MOS_TEMPORAL_TASK_QUEUE_PREFIX", value = var.name },
    # Images (Stability AI) and video (Luma Ray2) on Bedrock in us-west-2 (media.tf, OD-16).
    # An AWS administrator calls each model once in that Region's Bedrock console first, to
    # accept its Marketplace terms; until then generation answers with the provider's refusal.
    { name = "MOS_MEDIA_PROVIDER", value = "bedrock" },
    { name = "MOS_MEDIA_VIDEO_OUTPUT_URI", value = "s3://${aws_s3_bucket.media_videos.bucket}/videos" },
  ], local.notice_environment, local.sign_in_environment)
  # Platform sign-in clients (Connected accounts): ids in the clear, secrets from Secrets Manager.
  sign_in_environment = concat(
    local.google_sign_in ? [
      { name = "MOS_GOOGLE_OAUTH_CLIENT_ID", value = var.google_oauth_client_id },
      { name = "MOS_GOOGLE_ADS_ENABLED", value = tostring(var.google_ads_enabled) },
    ] : [],
    local.meta_sign_in ? [{ name = "MOS_META_APP_ID", value = var.meta_app_id }] : [],
    local.meta_sign_in && var.meta_login_config_id != "" ? [{ name = "MOS_META_LOGIN_CONFIG_ID", value = var.meta_login_config_id }] : [],
  )
  # The API starts and finishes sign-ins; the connectors worker refreshes tokens when it syncs.
  sign_in_secrets = concat(
    local.google_sign_in ? [{ name = "MOS_GOOGLE_OAUTH_CLIENT_SECRET", valueFrom = local.secret["google-oauth-client-secret"] }] : [],
    local.meta_sign_in ? [{ name = "MOS_META_APP_SECRET", valueFrom = local.secret["meta-app-secret"] }] : [],
    local.meta_webhook ? [{ name = "MOS_META_WEBHOOK_VERIFY_TOKEN", valueFrom = local.secret["meta-webhook-verify-token"] }] : [],
  )
  app_secrets = [
    { name = "MOS_DATABASE_URL", valueFrom = local.secret["database-url"] },
    { name = "MOS_REDIS_URL", valueFrom = local.secret["redis-url"] },
    { name = "MOS_EXECUTION_TOKEN_SECRET", valueFrom = local.secret["execution-token-secret"] },
    { name = "MOS_CONTACT_HASH_KEY", valueFrom = local.secret["contact-hash-key"] },
  ]
  # The API says which assistants are connected; the connectors worker asks them. Claude is
  # asked with the Claude API key the agents worker already has.
  ai_search_secrets = concat(
    [for k in local.ai_search_key_names : {
      name      = "MOS_${upper(replace(k, "-", "_"))}"
      valueFrom = local.secret[k]
    }],
    [{ name = "MOS_ANTHROPIC_API_KEY", valueFrom = local.secret["anthropic-api-key"] }],
  )
  temporal_secret = [{ name = "MOS_TEMPORAL_API_KEY", valueFrom = local.secret["temporal-api-key"] }]
  # Nano Banana pictures and Kling video (gemini_media.py, higgsfield_media.py), each only
  # when its key is given; the API and the agents
  # pool build the media gateway.
  media_secrets = concat(
    local.gemini_on ? [{ name = "MOS_MEDIA_GEMINI_API_KEY", valueFrom = local.secret["media-gemini-api-key"] }] : [],
    local.higgsfield_on ? [{ name = "MOS_MEDIA_HIGGSFIELD_API_KEY", valueFrom = local.secret["media-higgsfield-api-key"] }] : [],
    local.elevenlabs_on ? [{ name = "MOS_MEDIA_ELEVENLABS_API_KEY", valueFrom = local.secret["media-elevenlabs-api-key"] }] : [],
  )

  # Background processes, all from the API image (ADR-019): three Temporal worker pools and
  # the outbox relay. Each gets only the extra database login and secrets its job needs.
  workers = {
    orchestration = {
      command = ["python", "-m", "mos.cli", "worker", "--pool", "orchestration"]
      role    = aws_iam_role.api.arn
      cpu     = 512
      memory  = 1024
      env     = []
      secrets = [
        { name = "MOS_PURGE_DATABASE_URL", valueFrom = local.secret["purge-database-url"] },
        { name = "MOS_AUDITOR_DATABASE_URL", valueFrom = local.secret["auditor-database-url"] },
      ]
    }
    connectors = {
      command = ["python", "-m", "mos.cli", "worker", "--pool", "connectors"]
      role    = aws_iam_role.connectors.arn
      cpu     = 512
      memory  = 1024
      env     = []
      secrets = concat(local.ai_search_secrets, local.sign_in_secrets)
    }
    agents = {
      command = ["python", "-m", "mos.cli", "worker", "--pool", "agents"]
      role    = aws_iam_role.api.arn
      cpu     = 512
      memory  = 1024
      env     = [{ name = "MOS_MODEL_GATEWAY", value = "anthropic" }]
      secrets = concat([{ name = "MOS_ANTHROPIC_API_KEY", valueFrom = local.secret["anthropic-api-key"] }], local.media_secrets)
    }
    relay = {
      command = ["python", "-m", "mos.cli", "outbox-relay"]
      role    = aws_iam_role.api.arn
      cpu     = 256
      memory  = 512
      env     = []
      secrets = [{ name = "MOS_RELAY_DATABASE_URL", valueFrom = local.secret["relay-database-url"] }]
    }
  }
}

resource "aws_ecs_task_definition" "api" {
  family                   = "${var.name}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.api.arn
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }
  container_definitions = jsonencode([{
    name         = "api"
    image        = local.api_image
    essential    = true
    portMappings = [{ name = "api", containerPort = 8000, protocol = "tcp" }]
    # The own sign-in screens (sign_in_mode = "own"): the API also accepts WorkOS session
    # tokens for this client. Only this container has the WorkOS key it needs.
    # FORWARDED_ALLOW_IPS: uvicorn (--proxy-headers) takes the client address from
    # X-Forwarded-For. Only the web tier reaches this container (security group api_from_web),
    # and the web server sets that header itself to the visitor's address where the API counts
    # by visitor (company sign-in lookups).
    environment = concat(local.api_environment, [
      { name = "FORWARDED_ALLOW_IPS", value = "*" },
      ], local.own_sign_in ? [
      { name = "MOS_AUTH_SESSION_CLIENT_ID", value = var.oidc_client_id },
    ] : [])
    secrets = concat(local.app_secrets, [
      { name = "MOS_PLATFORM_DATABASE_URL", valueFrom = local.secret["platform-database-url"] },
      { name = "MOS_SIGN_IN_SUBJECT_KEY", valueFrom = local.secret["sign-in-subject-key"] },
      ], local.media_secrets, local.two_step ? [
      { name = "MOS_WORKOS_API_KEY", valueFrom = lookup(local.secret, "workos-api-key", "") },
    ] : [], local.ai_search_secrets, local.sign_in_secrets)
    healthCheck = {
      command     = ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
      interval    = 30
      timeout     = 5
      retries     = 3
      startPeriod = 20
    }
    logConfiguration = local.logs["api"]
  }])
}

# One-off at each deploy: migrate the schema, create or update every database login role, then
# create or update the Temporal schedules (audit chain check, retention, scheduled tasks).
resource "aws_ecs_task_definition" "migrate" {
  family                   = "${var.name}-migrate"
  requires_compatibilities = ["FARGATE"]
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }
  network_mode       = "awsvpc"
  cpu                = 256
  memory             = 512
  execution_role_arn = aws_iam_role.execution.arn
  task_role_arn      = aws_iam_role.api.arn
  container_definitions = jsonencode([{
    name      = "migrate"
    image     = local.api_image
    essential = true
    command = ["sh", "-c", join(" && ", [
      "alembic upgrade head",
      "python -m mos.cli observation-partitions",
      "python -m mos.cli db-bootstrap",
      "python -m mos.cli db-bootstrap --role relay",
      "python -m mos.cli db-bootstrap --role purge",
      "python -m mos.cli db-bootstrap --role platform",
      "python -m mos.cli db-bootstrap --role auditor",
      "python -m mos.cli schedules-bootstrap",
    ])]
    # Same settings as the API: hosted settings validation runs in every process.
    environment = local.api_environment
    secrets = concat(
      [
        { name = "MOS_MIGRATION_DATABASE_URL", valueFrom = local.secret["migration-database-url"] },
        { name = "MOS_APP_DB_PASSWORD", valueFrom = local.secret["app-db-password"] },
        { name = "MOS_EXECUTION_TOKEN_SECRET", valueFrom = local.secret["execution-token-secret"] },
        { name = "MOS_CONTACT_HASH_KEY", valueFrom = local.secret["contact-hash-key"] },
      ],
      [for r in ["relay", "purge", "platform", "auditor"] :
      { name = "MOS_${upper(r)}_DB_PASSWORD", valueFrom = local.secret["${r}-db-password"] }],
      local.temporal_secret,
    )
    logConfiguration = local.logs["migrate"]
  }])
}

resource "aws_ecs_task_definition" "web" {
  family                   = "${var.name}-web"
  requires_compatibilities = ["FARGATE"]
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }
  network_mode       = "awsvpc"
  cpu                = 512
  memory             = 1024
  execution_role_arn = aws_iam_role.execution.arn
  task_role_arn      = aws_iam_role.web.arn
  container_definitions = jsonencode([{
    name         = "web"
    image        = local.web_image
    essential    = true
    portMappings = [{ name = "web", containerPort = 3000, protocol = "tcp" }]
    environment = [
      { name = "MOS_ENVIRONMENT", value = "staging" },
      { name = "MOS_API_URL", value = "http://api:8000" },
      { name = "MOS_WEB_URL", value = "https://${var.domain_name}" },
      { name = "MOS_OIDC_ISSUER", value = var.oidc_issuer },
      { name = "MOS_OIDC_CLIENT_ID", value = var.oidc_client_id },
      { name = "MOS_OIDC_AUDIENCE", value = var.oidc_request_audience },
      # The platform admin sign-in's own client (empty: /admin sign-in is not configured).
      { name = "MOS_OIDC_ADMIN_CLIENT_ID", value = var.admin_oidc_client_id },
      # Sign in with Google, Apple or Microsoft buttons: those switched on in WorkOS.
      { name = "MOS_SIGN_IN_PROVIDERS", value = var.sign_in_providers },
      # The API presigns path-style URLs on the regional S3 endpoint.
      { name = "MOS_UPLOAD_ORIGIN", value = "https://s3.${var.region}.amazonaws.com" },
      # hosted: WorkOS's sign-in page. own: the app's own screens on the WorkOS API.
      { name = "MOS_SIGN_IN_MODE", value = local.own_sign_in ? "own" : "hosted" },
      { name = "MOS_WORKOS_CLIENT_ID", value = local.own_sign_in ? var.oidc_client_id : "" },
    ]
    secrets = concat([{ name = "MOS_SESSION_SECRET", valueFrom = local.secret["session-secret"] }], local.own_sign_in ? [
      { name = "MOS_WORKOS_API_KEY", valueFrom = lookup(local.secret, "workos-api-key", "") },
    ] : [])
    logConfiguration = local.logs["web"]
  }])
}

resource "aws_ecs_task_definition" "clamav" {
  family                   = "${var.name}-clamav"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  # Half a vCPU is enough to scan; the signatures need about 3 GiB. The official image is
  # built for x86 only, so this task stays X86_64 (the default) whatever cpu_architecture is.
  cpu                = 512
  memory             = 4096
  execution_role_arn = aws_iam_role.execution.arn
  container_definitions = jsonencode([{
    name             = "clamav"
    image            = var.clamav_image
    essential        = true
    portMappings     = [{ name = "clamav", containerPort = 3310, protocol = "tcp" }]
    logConfiguration = local.logs["clamav"]
  }])
}

resource "aws_ecs_task_definition" "worker" {
  for_each                 = local.workers
  family                   = "${var.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = each.value.role
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }
  container_definitions = jsonencode([{
    name        = each.key
    image       = local.api_image
    essential   = true
    command     = each.value.command
    environment = concat(local.api_environment, each.value.env)
    secrets     = concat(local.app_secrets, local.temporal_secret, each.value.secrets)
    # Workers drain in-flight work on SIGTERM (mos.orchestration.worker).
    stopTimeout      = 120
    logConfiguration = local.logs[each.key]
  }])
}

# --- services --------------------------------------------------------------------------------

locals {
  private_network = {
    subnets          = aws_subnet.private[*].id
    assign_public_ip = false
  }
}

resource "aws_ecs_service" "clamav" {
  name                   = "clamav"
  cluster                = aws_ecs_cluster.main.id
  task_definition        = aws_ecs_task_definition.clamav.arn
  desired_count          = 1
  launch_type            = "FARGATE"
  enable_execute_command = false
  network_configuration {
    subnets          = local.private_network.subnets
    assign_public_ip = false
    security_groups  = [aws_security_group.clamav.id]
  }
  service_connect_configuration {
    enabled = true
    service {
      port_name = "clamav"
      # Without dns_name the alias is "clamav.<namespace>", and callers use the bare name.
      client_alias {
        port     = 3310
        dns_name = "clamav"
      }
    }
  }
}

resource "aws_ecs_service" "api" {
  name            = "api"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.api.arn
  desired_count   = var.api_desired_count
  launch_type     = "FARGATE"
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = local.private_network.subnets
    assign_public_ip = false
    security_groups  = [aws_security_group.api.id]
  }
  service_connect_configuration {
    enabled = true
    service {
      port_name = "api"
      # Without dns_name the alias is "api.<namespace>", and callers use the bare name.
      client_alias {
        port     = 8000
        dns_name = "api"
      }
    }
  }
  # The deploy workflow rolls out new task definition revisions.
  lifecycle { ignore_changes = [task_definition] }
}

resource "aws_ecs_service" "web" {
  name            = "web"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.web.arn
  desired_count   = 1
  launch_type     = "FARGATE"
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = local.private_network.subnets
    assign_public_ip = false
    security_groups  = [aws_security_group.web.id]
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.web.arn
    container_name   = "web"
    container_port   = 3000
  }
  service_connect_configuration { enabled = true }
  lifecycle { ignore_changes = [task_definition] }
  depends_on = [aws_lb_listener.https]
}

resource "aws_ecs_service" "worker" {
  for_each        = local.workers
  name            = each.key
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.worker[each.key].arn
  desired_count   = var.worker_desired_count
  # Workers and the relay may run on Spot: when AWS takes a task back (2 minutes' warning,
  # SIGTERM), Temporal hands its work to the next task, so the work is delayed, never lost.
  capacity_provider_strategy {
    capacity_provider = var.workers_on_spot ? "FARGATE_SPOT" : "FARGATE"
    weight            = 1
  }
  # AWS needs a new deployment to move a service to another capacity provider.
  force_new_deployment = true
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  network_configuration {
    subnets          = local.private_network.subnets
    assign_public_ip = false
    # Same reach as the API: database, cache, ClamAV, HTTPS out, and Temporal Cloud.
    security_groups = [aws_security_group.api.id]
  }
  # Calls clamav by name; offers nothing itself.
  service_connect_configuration { enabled = true }
  lifecycle { ignore_changes = [task_definition] }
  depends_on = [aws_ecs_cluster_capacity_providers.main]
}

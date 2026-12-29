variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "name" {
  description = "Prefix for every resource; also the ECS cluster and ECR namespace."
  type        = string
  default     = "mos-staging"
}

variable "domain_name" {
  description = "Public host name of the web app, e.g. staging.example.com."
  type        = string
}

variable "certificate_arn" {
  description = <<-EOT
    ACM certificate for domain_name in this region. Leave empty and Terraform requests one:
    apply with -target=aws_acm_certificate.web first, add the certificate_validation records
    it outputs to your DNS, then apply everything (it waits for the certificate to be issued).
  EOT
  type        = string
  default     = ""
}

variable "image_tag" {
  description = "Image tag to run; the deploy workflow passes the commit SHA."
  type        = string
  default     = "bootstrap"
}

variable "oidc_issuer" {
  description = "Login provider issuer URL (OD-06). Web and API refuse to start without it."
  type        = string
}

variable "oidc_client_id" {
  type = string
}

variable "oidc_audience" {
  description = "Audience the API expects in access tokens."
  type        = string
  default     = "mos-api"
}

variable "oidc_request_audience" {
  description = <<-EOT
    The `audience` parameter the web app sends when it asks the provider to sign someone in.
    Empty sends none: WorkOS AuthKit sets the token's audience itself (the environment's
    client id) and is sent to a dead end when given one. Auth0-style providers need it.
  EOT
  type        = string
  default     = ""
}

variable "admin_oidc_client_id" {
  description = <<-EOT
    The platform admin sign-in's own OAuth client (backlog 1.7.3). With WorkOS AuthKit, a
    second Connect OAuth app: every app's tokens carry the same audience, so the admin API
    tells the admin sign-in apart by the token's client_id. Empty: /admin cannot sign in.
  EOT
  type        = string
  default     = ""
}

variable "sign_in_providers" {
  description = <<-EOT
    The "Continue with ..." buttons in the sign-in pop-up, comma separated: google, apple,
    microsoft. List only those switched on in the WorkOS dashboard (Authentication). Empty:
    only email and company sign-in.
  EOT
  type        = string
  default     = ""
  validation {
    condition     = can(regex("^((google|apple|microsoft)(,(google|apple|microsoft))*)?$", var.sign_in_providers))
    error_message = "Use google, apple and microsoft, separated by commas."
  }
}

variable "sign_in_mode" {
  description = <<-EOT
    hosted: people sign in on WorkOS's own page (today). own: on the app's own screens, which
    use the WorkOS API (needs workos_api_key). Try "own" on staging before switching for real.
  EOT
  type        = string
  default     = "hosted"
  validation {
    condition     = contains(["hosted", "own"], var.sign_in_mode)
    error_message = "Use hosted or own."
  }
}

variable "platform_admin_subjects" {
  description = "Login provider user ids allowed into /admin (WorkOS: user_...). Empty: nobody."
  type        = list(string)
  default     = []
}

variable "step_up_provider_requires_mfa" {
  description = <<-EOT
    True only once the login provider refuses every sign-in without a second factor
    (WorkOS: Authentication, Features, Multi-factor auth set to Required). Its tokens say
    nothing about the factor, so a recent sign-in then counts as one for step-up and /admin.
  EOT
  type        = bool
  default     = false
}

variable "workos_api_key" {
  description = <<-EOT
    WorkOS API key (sk_...) for the two-step sign-in card in Preferences: the API reads a
    person's authenticator factors at WorkOS and removes them when they move to a new phone.
    Empty: the card is hidden. Stored in Secrets Manager.
  EOT
  type        = string
  sensitive   = true
  default     = ""
}

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "db_instance_class" {
  description = "db.t4g.small (2 GiB) before launch (owner, 2026-12-28). A change applies at once, with 5-10 minutes of downtime: take a snapshot first (infra workflow input snapshot)."
  type        = string
  default     = "db.t4g.small"
}

variable "nat_instance_type" {
  description = "The NAT instance's size (network.tf). t4g.micro: about USD 6 a month; ECR layers and S3 skip it through the S3 endpoint."
  type        = string
  default     = "t4g.micro"
}

variable "redis_node_type" {
  type    = string
  default = "cache.t4g.micro"
}

variable "clamav_image" {
  description = "ClamAV daemon image. Mirror it into ECR before production."
  type        = string
  default     = "clamav/clamav:1.5"
}

# --- background work (ADR-019) -------------------------------------------------------------------

variable "temporal_address" {
  description = "Temporal Cloud namespace endpoint for API keys, e.g. ap-south-1.aws.api.temporal.io:7233."
  type        = string
}

variable "temporal_namespace" {
  description = "Temporal Cloud namespace, e.g. mos-staging.abc12."
  type        = string
}

variable "temporal_api_key" {
  description = "Temporal Cloud API key for the namespace. Stored in Secrets Manager."
  type        = string
  sensitive   = true
}

variable "anthropic_api_key" {
  description = "Claude API key (workspace-scoped) for the agents worker's model gateway. Stored in Secrets Manager."
  type        = string
  sensitive   = true
}

# AI search visibility (backlog AS.2): each key is optional. An assistant without a key shows
# as "not connected yet" and is never asked.
variable "google_places_api_key" {
  description = "Google Maps Platform API key with Places API (New) on, for Map Grid. Empty: test data only."
  type        = string
  sensitive   = true
  default     = ""
}

variable "openai_api_key" {
  description = "OpenAI API key for the AI search check (ChatGPT). Empty: not connected."
  type        = string
  sensitive   = true
  default     = ""
}

variable "gemini_api_key" {
  description = "Gemini API key (paid tier) for the AI search check. Empty: not connected."
  type        = string
  sensitive   = true
  default     = ""
}

variable "perplexity_api_key" {
  description = "Perplexity API key for the AI search check. Empty: not connected."
  type        = string
  sensitive   = true
  default     = ""
}

variable "deepseek_api_key" {
  description = "DeepSeek API key for the AI search check. Empty: not connected."
  type        = string
  sensitive   = true
  default     = ""
}

variable "media_gemini_api_key" {
  description = "Gemini API key for Google's Nano Banana picture models, from a Google Cloud project with billing on (on the free tier Google uses prompts to improve its products). Empty leaves pictures on Stability AI. Stored in Secrets Manager."
  type        = string
  sensitive   = true
  default     = ""
}

variable "media_higgsfield_api_key" {
  description = "Higgsfield API key as '<key id>:<key secret>' for Kling 3.0 video in front of Luma Ray2. Empty leaves video on Luma. Stored in Secrets Manager."
  type        = string
  sensitive   = true
  default     = ""
}

variable "media_elevenlabs_api_key" {
  description = "ElevenLabs API key for Starring You (a member's own cloned voice, ADR-045). Must be on a paid plan (Starter or higher): the free plan has no voice cloning and no commercial licence. Empty leaves own voices off. Stored in Secrets Manager."
  type        = string
  sensitive   = true
  default     = ""
}

variable "api_desired_count" {
  description = "Copies of the API behind the load balancer. A deploy starts the new copy before it stops the old one, so one copy has no gap in a deploy; a crash means 1-2 minutes without the signed-in app. Two double what it can serve. The owner asked for two on 2026-12-20, then for one until launch on 2026-12-28 to save cost: set 2 again before launch."
  type        = number
  default     = 1
}

variable "cpu_architecture" {
  description = "X86_64 or ARM64 (Graviton, about 45% cheaper on Fargate). Must match the images the deploy workflow builds (it builds on an ARM runner for ARM64). ClamAV stays X86_64."
  type        = string
  default     = "ARM64"
  validation {
    condition     = contains(["X86_64", "ARM64"], var.cpu_architecture)
    error_message = "cpu_architecture is X86_64 or ARM64."
  }
}

variable "workers_on_spot" {
  description = "Run the worker pools and the outbox relay on Fargate Spot (about 70% cheaper; AWS may take a task back with 2 minutes' warning, and Temporal retries its work)."
  type        = bool
  default     = true
}

variable "container_insights" {
  description = "CloudWatch Container Insights on the cluster (paid metrics per task)."
  type        = bool
  default     = false
}

variable "worker_desired_count" {
  description = "Tasks per worker pool and for the outbox relay."
  type        = number
  default     = 1
}

variable "notice_email_from" {
  description = "Address the product's own notices (the daily approval digest) are sent from, at a domain verified in this account's Amazon SES. Empty: none are sent."
  type        = string
  default     = ""
}

variable "notice_email_region" {
  description = "Region of that SES identity. Empty: the deployment's region."
  type        = string
  default     = ""
}

# Platform sign-in (Connected accounts): Google for Analytics, Search Console and Google Ads;
# Meta (Facebook Login) for Facebook Pages and Instagram. Each provider's redirect URL is
# https://<domain_name>/integrations/callback. Empty leaves that provider's tiles on
# "Coming soon".
variable "google_oauth_client_id" {
  description = "Google OAuth client ID (Web application, ...apps.googleusercontent.com) from Google Cloud console, APIs & Services, Credentials."
  type        = string
  default     = ""
}

variable "google_oauth_client_secret" {
  description = "That Google OAuth client's secret. Stored in Secrets Manager."
  type        = string
  sensitive   = true
  default     = ""
}

variable "google_ads_enabled" {
  description = "Open Google Ads sign-in once the Google OAuth client's Cloud project has Google Ads API Explorer access or more (Test access is refused on real ad accounts)."
  type        = bool
  default     = false
}

variable "meta_app_id" {
  description = "Meta app ID (Business type app with Facebook Login for Business) from developers.facebook.com, App settings, Basic."
  type        = string
  default     = ""
}

variable "meta_app_secret" {
  description = "That Meta app's App secret. Stored in Secrets Manager."
  type        = string
  sensitive   = true
  default     = ""
}

variable "meta_webhook_verify_token" {
  description = "A random string you choose (openssl rand -hex 24) and also type into the Meta app's Webhooks settings as the Verify token: Meta sends it once when the callback URL is added. Stored in Secrets Manager."
  type        = string
  sensitive   = true
  default     = ""
}

variable "meta_login_config_id" {
  description = "Optional Facebook Login for Business configuration ID; sent in place of the list of permissions, as Meta recommends for business apps."
  type        = string
  default     = ""
}

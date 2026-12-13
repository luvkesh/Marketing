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
  description = "ACM certificate for domain_name in this region (DNS-validated by you)."
  type        = string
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

variable "vpc_cidr" {
  type    = string
  default = "10.40.0.0/16"
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.medium"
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

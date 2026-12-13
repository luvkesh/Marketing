terraform {
  required_version = ">= 1.10"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "~> 6.75" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
  # Partial configuration: `terraform init -backend-config=backend.hcl`, where backend.hcl
  # names the bucket created by ../bootstrap (see backend.hcl.example).
  backend "s3" {
    key          = "staging/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "mos", environment = "staging", managed_by = "terraform" }
  }
}

data "aws_caller_identity" "current" {}
data "aws_availability_zones" "available" { state = "available" }

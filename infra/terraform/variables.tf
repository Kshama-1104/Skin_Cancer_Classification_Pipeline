variable "project_name" {
  description = "Resource naming prefix."
  type        = string
  default     = "skin-cancer-ai"
}

variable "environment" {
  description = "Deployment environment (staging or production)."
  type        = string
  default     = "production"

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be either 'staging' or 'production'."
  }
}

variable "aws_region" {
  description = "AWS deployment region (configured: ap-southeast-2 Sydney)."
  type        = string
  default     = "ap-southeast-2"
}

variable "availability_zones" {
  description = "At least two AZs in the target region for ALB and RDS subnets."
  type        = list(string)
  default     = ["ap-southeast-2a", "ap-southeast-2b"]

  validation {
    condition     = length(var.availability_zones) >= 2
    error_message = "Provide at least two availability zones."
  }
}

variable "vpc_cidr" {
  description = "VPC CIDR block."
  type        = string
  default     = "10.20.0.0/16"
}

variable "enable_nat_gateway" {
  description = "False = Zero-NAT Beta (tasks in public subnets with strict SGs, RDS isolated private); True = Private-Subnet Production behind NAT Gateway."
  type        = bool
  default     = false
}

variable "enable_ephemeral_runtime" {
  description = "False retains only the ~$2.41/mo persistent foundation (VPC, IAM, KMS, Secrets Manager, S3, ECR) for idle staging; True provisions on-demand ALB, ECS, RDS, and runtime CloudWatch alarms."
  type        = bool
  default     = false

  validation {
    condition     = var.environment != "production" || var.enable_ephemeral_runtime
    error_message = "Production requires enable_ephemeral_runtime = true; disabling ALB/ECS/RDS is allowed only in non-production staging."
  }
}

variable "alb_ingress_cidrs" {
  description = "CIDR blocks allowed to reach the internet-facing ALB. Non-production HTTP-only smoke tests must restrict these to non-wildcard CIDRs (>= /8)."
  type        = list(string)
  default     = ["0.0.0.0/0"]

  validation {
    condition     = length(var.alb_ingress_cidrs) > 0 && alltrue([for cidr in var.alb_ingress_cidrs : can(cidrhost(trimspace(cidr), 0))])
    error_message = "alb_ingress_cidrs must contain one or more valid IPv4/IPv6 CIDR blocks."
  }
}

variable "acm_certificate_arn" {
  description = "ACM certificate ARN for HTTPS listener on port 443. Required when environment = \"production\"; empty is allowed only in non-production with restricted alb_ingress_cidrs."
  type        = string
  default     = ""

  validation {
    condition = trimspace(var.acm_certificate_arn) == "" || can(
      regex("^arn:aws[a-z-]*:acm:[a-z0-9-]+:[0-9]{12}:certificate/[a-zA-Z0-9-]+$", trimspace(var.acm_certificate_arn))
    )
    error_message = "acm_certificate_arn must be empty or a valid AWS ACM certificate ARN."
  }
}

variable "api_image_tag" {
  description = "Immutable ECR image tag deployed to the ECS API task definition."
  type        = string
  default     = "1.2.3"

  validation {
    condition     = length(trimspace(var.api_image_tag)) > 0
    error_message = "api_image_tag must not be empty."
  }
}

variable "worker_image_tag" {
  description = "Immutable ECR image tag deployed to the ECS Research Worker task definition."
  type        = string
  default     = "1.2.2"

  validation {
    condition     = length(trimspace(var.worker_image_tag)) > 0
    error_message = "worker_image_tag must not be empty."
  }
}

variable "migrate_image_tag" {
  description = "Immutable ECR image tag used by the one-shot ECS database migration task definition."
  type        = string
  default     = "1.2.3"

  validation {
    condition     = length(trimspace(var.migrate_image_tag)) > 0
    error_message = "migrate_image_tag must not be empty."
  }
}

variable "api_cpu" {
  description = "Fargate CPU units for API task (1024 = 1 vCPU)."
  type        = number
  default     = 1024
}

variable "api_memory" {
  description = "Fargate memory MiB for API task (2048 = 2 GiB)."
  type        = number
  default     = 2048
}

variable "api_desired_count" {
  description = "Desired ECS API task count (keep 0 until ECR image and Secrets Manager secrets are populated)."
  type        = number
  default     = 0
}

variable "worker_cpu" {
  description = "Fargate CPU units for Worker task (1024 = 1 vCPU)."
  type        = number
  default     = 1024
}

variable "worker_memory" {
  description = "Fargate memory MiB for Worker task (2048 = 2 GiB)."
  type        = number
  default     = 2048
}

variable "worker_desired_count" {
  description = "Desired ECS Worker task count (keep 0 when idle or until image/secrets are ready)."
  type        = number
  default     = 0
}

variable "worker_concurrency" {
  description = "Maximum concurrent isolated child processes per worker task."
  type        = number
  default     = 1
}

variable "rds_instance_class" {
  description = "RDS PostgreSQL instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "rds_allocated_storage" {
  description = "Initial RDS gp3 storage in GiB."
  type        = number
  default     = 20
}

variable "rds_multi_az" {
  description = "Enable Multi-AZ high availability for RDS PostgreSQL."
  type        = bool
  default     = false
}

variable "rds_deletion_protection" {
  description = "Prevent accidental deletion of RDS instance."
  type        = bool
  default     = true
}

variable "cors_allowed_origins" {
  description = "Explicit comma-separated CORS origins (never '*')."
  type        = string
  default     = "https://app.example.org"
}

variable "enable_repo_verified_model" {
  description = "Whether containers load the bundled verified MobileNetV3 repository checkpoint."
  type        = bool
  default     = true
}

variable "model_s3_key" {
  description = "Optional S3 object key inside artifacts/models bucket for external TorchScript model bootstrap."
  type        = string
  default     = ""
}

variable "model_sha256" {
  description = "Expected 64-char SHA-256 hex digest when loading external MODEL_S3_KEY / MODEL_PATH."
  type        = string
  default     = ""
}

variable "alarm_email" {
  description = "Optional email address subscribed to CloudWatch alarm notifications."
  type        = string
  default     = ""
}

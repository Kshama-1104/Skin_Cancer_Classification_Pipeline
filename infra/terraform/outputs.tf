output "aws_region" {
  description = "Deployed AWS region."
  value       = var.aws_region
}

output "ephemeral_runtime_enabled" {
  description = "Whether on-demand runtime infrastructure (ALB, ECS, RDS, alarms) is enabled."
  value       = var.enable_ephemeral_runtime
}

output "alb_dns_name" {
  description = "Application Load Balancer DNS endpoint (null when ephemeral runtime is disabled)."
  value       = try(aws_lb.api[0].dns_name, null)
}

output "alb_url" {
  description = "Application Load Balancer base URL (null when ephemeral runtime is disabled)."
  value       = var.enable_ephemeral_runtime ? (local.has_acm_cert ? "https://${aws_lb.api[0].dns_name}" : "http://${aws_lb.api[0].dns_name}") : null
}

output "ecr_repository_url" {
  description = "Private ECR repository URL for pushing API/Worker images."
  value       = aws_ecr_repository.api.repository_url
}

output "s3_bucket_name" {
  description = "Private encrypted S3 bucket for staged research inputs, artifacts, and models."
  value       = aws_s3_bucket.artifacts.bucket
}

output "rds_endpoint" {
  description = "Private RDS PostgreSQL endpoint (null when ephemeral runtime is disabled)."
  value       = try(aws_db_instance.postgres[0].endpoint, null)
}

output "rds_master_user_secret_arn" {
  description = "AWS-managed Secrets Manager ARN containing the RDS master password (null when ephemeral runtime is disabled)."
  value       = try(aws_db_instance.postgres[0].master_user_secret[0].secret_arn, null)
}

output "kms_key_arn" {
  description = "Platform KMS key ARN used across S3, RDS, Secrets Manager, and ECR."
  value       = aws_kms_key.platform.arn
}

output "secrets_manager_secret_names" {
  description = "Secrets Manager secret names that must be populated before ECS service deployment."
  value = {
    database_url   = aws_secretsmanager_secret.database_url.name
    jwt_secret_key = aws_secretsmanager_secret.jwt_secret_key.name
    api_key_pepper = aws_secretsmanager_secret.api_key_pepper.name
  }
}

output "ecs_cluster_name" {
  description = "ECS cluster hosting API, Worker, and Migration tasks (null when ephemeral runtime is disabled)."
  value       = try(aws_ecs_cluster.main[0].name, null)
}

output "api_service_name" {
  description = "ECS API service name (null when ephemeral runtime is disabled)."
  value       = try(aws_ecs_service.api[0].name, null)
}

output "worker_service_name" {
  description = "ECS Worker service name (null when ephemeral runtime is disabled)."
  value       = try(aws_ecs_service.worker[0].name, null)
}

output "ecs_task_subnet_ids" {
  description = "Subnet IDs assigned to ECS tasks (and one-shot migration task)."
  value       = local.task_subnet_ids
}

output "ecs_assign_public_ip" {
  description = "Whether ECS tasks receive a public IP (true for zero-NAT beta, false for NAT production)."
  value       = local.task_assign_pub_ip
}

output "worker_security_group_id" {
  description = "Zero-ingress ECS task security group ID suitable for both Worker and one-shot Migration tasks."
  value       = aws_security_group.worker.id
}

output "migration_task_definition" {
  description = "Task definition family:revision to run `alembic upgrade head` before service rollout (null when ephemeral runtime is disabled)."
  value       = try(aws_ecs_task_definition.migrate[0].family, null)
}

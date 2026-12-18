resource "aws_ecs_cluster" "main" {
  count = var.enable_ephemeral_runtime ? 1 : 0
  name  = "${local.name_prefix}-cluster"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "api" {
  count             = var.enable_ephemeral_runtime ? 1 : 0
  name              = "/ecs/${local.name_prefix}/api"
  retention_in_days = 30
}

resource "aws_cloudwatch_log_group" "worker" {
  count             = var.enable_ephemeral_runtime ? 1 : 0
  name              = "/ecs/${local.name_prefix}/worker"
  retention_in_days = 30
}

resource "aws_cloudwatch_log_group" "migrate" {
  count             = var.enable_ephemeral_runtime ? 1 : 0
  name              = "/ecs/${local.name_prefix}/migrate"
  retention_in_days = 30
}

locals {
  api_image_uri     = "${aws_ecr_repository.api.repository_url}:${trimspace(var.api_image_tag)}"
  worker_image_uri  = "${aws_ecr_repository.api.repository_url}:${trimspace(var.worker_image_tag)}"
  migrate_image_uri = "${aws_ecr_repository.api.repository_url}:${trimspace(var.migrate_image_tag)}"

  common_env = concat(
    [
      { name = "ENVIRONMENT", value = var.environment },
      { name = "STORAGE_BACKEND", value = "s3" },
      { name = "S3_BUCKET_NAME", value = aws_s3_bucket.artifacts.bucket },
      { name = "S3_REGION", value = var.aws_region },
      { name = "S3_KEY_PREFIX", value = "research" },
      { name = "S3_SSE_ALGORITHM", value = "aws:kms" },
      { name = "S3_KMS_KEY_ID", value = aws_kms_key.platform.arn },
      { name = "S3_USE_SSL", value = "true" },
      { name = "DB_SSL_MODE", value = "verify-full" },
      { name = "DB_SSL_ROOT_CERT", value = "/app/certs/rds-global-bundle.pem" },
      { name = "CORS_ALLOWED_ORIGINS", value = var.cors_allowed_origins },
      { name = "ALLOW_UNAUTHENTICATED_PREDICT_IN_DEV", value = "false" },
      { name = "ENABLE_REPO_VERIFIED_MODEL", value = tostring(var.enable_repo_verified_model) },
      { name = "VERIFY_SHA256", value = "true" },
      { name = "TORCH_DEVICE", value = "cpu" },
      { name = "OMP_NUM_THREADS", value = "1" },
      { name = "MKL_NUM_THREADS", value = "1" },
      { name = "LOG_JSON", value = "true" },
      { name = "REPO_ROOT", value = "/app" },
    ],
    local.has_model_s3_key ? [
      { name = "MODEL_S3_KEY", value = var.model_s3_key },
      { name = "MODEL_PATH", value = "/models/deployed_model.pt" },
      { name = "MODEL_SHA256", value = var.model_sha256 },
    ] : []
  )

  common_secrets = [
    { name = "DATABASE_URL", valueFrom = aws_secretsmanager_secret.database_url.arn },
    { name = "JWT_SECRET_KEY", valueFrom = aws_secretsmanager_secret.jwt_secret_key.arn },
    { name = "API_KEY_PEPPER", valueFrom = aws_secretsmanager_secret.api_key_pepper.arn },
  ]
}

resource "aws_ecs_task_definition" "api" {
  count                    = var.enable_ephemeral_runtime ? 1 : 0
  family                   = "${local.name_prefix}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.api_cpu
  memory                   = var.api_memory
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn
  task_role_arn            = aws_iam_role.api_task.arn
  skip_destroy             = true

  lifecycle {
    create_before_destroy = true
  }

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "api"
      image     = local.api_image_uri
      essential = true
      portMappings = [
        {
          containerPort = 8000
          hostPort      = 8000
          protocol      = "tcp"
        }
      ]
      environment = concat(local.common_env, [
        { name = "APP_VERSION", value = trimspace(var.api_image_tag) },
        { name = "RESEARCH_ROLE_MODE", value = "api" },
        { name = "ENABLE_EMBEDDED_RESEARCH_WORKER", value = "false" },
        { name = "TRUSTED_PROXY_CIDRS", value = var.vpc_cidr },
      ])
      secrets = local.common_secrets
      healthCheck = {
        command     = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)\""]
        interval    = 30
        timeout     = 5
        retries     = 3
        startPeriod = 20
      }
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.api[0].name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])
}

resource "aws_ecs_task_definition" "worker" {
  count                    = var.enable_ephemeral_runtime ? 1 : 0
  family                   = "${local.name_prefix}-worker"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.worker_cpu
  memory                   = var.worker_memory
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn
  task_role_arn            = aws_iam_role.worker_task.arn
  skip_destroy             = true

  lifecycle {
    create_before_destroy = true
  }

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name        = "worker"
      image       = local.worker_image_uri
      essential   = true
      stopTimeout = 90
      command     = ["python", "-m", "api.app.research.worker_daemon"]
      environment = concat(local.common_env, [
        { name = "RESEARCH_ROLE_MODE", value = "worker" },
        { name = "RESEARCH_WORKER_CONCURRENCY", value = tostring(var.worker_concurrency) },
      ])
      secrets = local.common_secrets
      healthCheck = {
        command     = ["CMD-SHELL", "python -m api.app.research.worker_daemon --healthcheck"]
        interval    = 30
        timeout     = 10
        retries     = 3
        startPeriod = 30
      }
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.worker[0].name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])
}

resource "aws_ecs_task_definition" "migrate" {
  count                    = var.enable_ephemeral_runtime ? 1 : 0
  family                   = "${local.name_prefix}-migrate"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn
  task_role_arn            = aws_iam_role.migrate_task.arn
  skip_destroy             = true

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([
    {
      name      = "migrate"
      image     = local.migrate_image_uri
      essential = true
      command   = ["alembic", "-c", "/app/api/alembic.ini", "upgrade", "head"]
      environment = [
        { name = "ENVIRONMENT", value = var.environment },
        { name = "DB_SSL_MODE", value = "verify-full" },
        { name = "DB_SSL_ROOT_CERT", value = "/app/certs/rds-global-bundle.pem" },
        { name = "PGSSLMODE", value = "verify-full" },
        { name = "PGSSLROOTCERT", value = "/app/certs/rds-global-bundle.pem" },
        { name = "REPO_ROOT", value = "/app" },
      ]
      secrets = [
        { name = "DATABASE_URL", valueFrom = aws_secretsmanager_secret.database_url.arn },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = aws_cloudwatch_log_group.migrate[0].name
          awslogs-region        = var.aws_region
          awslogs-stream-prefix = "ecs"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "api" {
  count           = var.enable_ephemeral_runtime ? 1 : 0
  name            = "${local.name_prefix}-api"
  cluster         = aws_ecs_cluster.main[0].id
  task_definition = aws_ecs_task_definition.api[0].arn
  desired_count   = var.api_desired_count
  launch_type     = "FARGATE"

  health_check_grace_period_seconds = 60

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = local.task_subnet_ids
    security_groups  = [aws_security_group.api.id]
    assign_public_ip = local.task_assign_pub_ip
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.api[0].arn
    container_name   = "api"
    container_port   = 8000
  }

  depends_on = [aws_lb_listener.http]
}

resource "aws_ecs_service" "worker" {
  count           = var.enable_ephemeral_runtime ? 1 : 0
  name            = "${local.name_prefix}-worker"
  cluster         = aws_ecs_cluster.main[0].id
  task_definition = aws_ecs_task_definition.worker[0].arn
  desired_count   = var.worker_desired_count
  launch_type     = "FARGATE"

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = local.task_subnet_ids
    security_groups  = [aws_security_group.worker.id]
    assign_public_ip = local.task_assign_pub_ip
  }
}

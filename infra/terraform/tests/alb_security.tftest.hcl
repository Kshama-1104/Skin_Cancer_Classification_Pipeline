mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
      arn        = "arn:aws:iam::123456789012:root"
      user_id    = "AIDATESTEXAMPLE123456"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }
}

run "rejects_production_without_acm_certificate" {
  command = plan

  variables {
    environment              = "production"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["0.0.0.0/0"]
  }

  expect_failures = [
    aws_lb_listener.http[0],
  ]
}

run "rejects_production_without_acm_even_with_restricted_cidrs" {
  command = plan

  variables {
    environment              = "production"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["203.0.113.10/32"]
  }

  expect_failures = [
    aws_lb_listener.http[0],
  ]
}

run "rejects_staging_http_with_wildcard_cidr" {
  command = plan

  variables {
    environment              = "staging"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["0.0.0.0/0"]
  }

  expect_failures = [
    aws_lb_listener.http[0],
  ]
}

run "rejects_invalid_acm_certificate_arn" {
  command = plan

  variables {
    environment              = "production"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = "not-a-valid-acm-arn"
    alb_ingress_cidrs        = ["0.0.0.0/0"]
  }

  expect_failures = [
    var.acm_certificate_arn,
  ]
}

run "rejects_production_with_ephemeral_runtime_disabled" {
  command = plan

  variables {
    environment              = "production"
    enable_ephemeral_runtime = false
    acm_certificate_arn      = "arn:aws:acm:ap-southeast-2:123456789012:certificate/11111111-2222-3333-4444-555555555555"
    alb_ingress_cidrs        = ["0.0.0.0/0"]
  }

  expect_failures = [
    var.enable_ephemeral_runtime,
  ]
}

run "allows_production_with_valid_acm_https_redirect_and_checks_wiring" {
  command = plan

  variables {
    environment              = "production"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = "arn:aws:acm:ap-southeast-2:123456789012:certificate/11111111-2222-3333-4444-555555555555"
    alb_ingress_cidrs        = ["0.0.0.0/0"]
  }

  assert {
    condition     = var.aws_region == "ap-southeast-2"
    error_message = "Default deployment region must remain ap-southeast-2 (Sydney)."
  }

  assert {
    condition     = length(aws_lb_listener.https) == 1
    error_message = "Production HTTPS listener must be created when acm_certificate_arn is set."
  }

  assert {
    condition     = aws_lb_listener.http[0].default_action[0].type == "redirect"
    error_message = "HTTP listener must redirect to HTTPS 443 when acm_certificate_arn is set."
  }

  assert {
    condition     = aws_db_instance.postgres[0].storage_encrypted == true && aws_db_instance.postgres[0].publicly_accessible == false
    error_message = "RDS PostgreSQL must stay KMS-encrypted and non-public."
  }
}

run "allows_staging_restricted_http_smoke" {
  command = plan

  variables {
    environment              = "staging"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["203.0.113.10/32"]
  }

  assert {
    condition     = length(aws_lb_listener.https) == 0
    error_message = "HTTPS listener should be absent when staging smoke mode omits ACM cert."
  }

  assert {
    condition     = aws_lb_listener.http[0].default_action[0].type == "forward"
    error_message = "Restricted staging smoke mode should allow HTTP forward."
  }
}

run "allows_staging_persistent_foundation_only" {
  command = plan

  variables {
    environment              = "staging"
    enable_ephemeral_runtime = false
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["203.0.113.10/32"]
  }

  assert {
    condition     = length(aws_lb.api) == 0 && length(aws_lb_target_group.api) == 0 && length(aws_lb_listener.http) == 0 && length(aws_lb_listener.https) == 0
    error_message = "ALB resources must not be planned when enable_ephemeral_runtime is false."
  }

  assert {
    condition     = length(aws_db_instance.postgres) == 0 && length(aws_db_subnet_group.main) == 0 && length(aws_db_parameter_group.postgres16) == 0
    error_message = "RDS resources must not be planned when enable_ephemeral_runtime is false."
  }

  assert {
    condition     = length(aws_ecs_cluster.main) == 0 && length(aws_ecs_service.api) == 0 && length(aws_ecs_service.worker) == 0 && length(aws_ecs_task_definition.api) == 0 && length(aws_ecs_task_definition.worker) == 0 && length(aws_ecs_task_definition.migrate) == 0
    error_message = "ECS runtime resources must not be planned when enable_ephemeral_runtime is false."
  }

  assert {
    condition     = length(aws_cloudwatch_log_group.api) == 0 && length(aws_cloudwatch_metric_alarm.rds_cpu_high) == 0
    error_message = "Runtime log groups and CloudWatch alarms must not be planned when enable_ephemeral_runtime is false."
  }

  assert {
    condition     = output.ephemeral_runtime_enabled == false && output.alb_dns_name == null && output.alb_url == null && output.rds_endpoint == null && output.ecs_cluster_name == null
    error_message = "Conditional runtime outputs must evaluate cleanly to null when enable_ephemeral_runtime is false."
  }

  assert {
    condition     = aws_vpc_security_group_egress_rule.api_https.from_port == 443 && aws_vpc_security_group_egress_rule.api_https.cidr_ipv4 == "0.0.0.0/0" && aws_vpc_security_group_egress_rule.api_to_rds.from_port == 5432
    error_message = "API security group must retain standalone TCP 443 and TCP 5432 egress rules."
  }

  assert {
    condition     = aws_vpc_security_group_egress_rule.worker_https.from_port == 443 && aws_vpc_security_group_egress_rule.worker_https.cidr_ipv4 == "0.0.0.0/0" && aws_vpc_security_group_egress_rule.worker_to_rds.from_port == 5432
    error_message = "Worker security group must retain standalone TCP 443 and TCP 5432 egress rules."
  }
}

run "supports_independent_api_worker_migrate_image_tags" {
  command = plan

  override_resource {
    target          = aws_ecr_repository.api
    override_during = plan
    values = {
      repository_url = "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/skin-cancer-ai-staging-api"
    }
  }

  override_resource {
    target          = aws_s3_bucket.artifacts
    override_during = plan
    values = {
      bucket = "skin-cancer-ai-staging-research-123456789012-ap-southeast-2"
    }
  }

  override_resource {
    target          = aws_kms_key.platform
    override_during = plan
    values = {
      arn = "arn:aws:kms:ap-southeast-2:123456789012:key/11111111-2222-3333-4444-555555555555"
    }
  }

  override_resource {
    target          = aws_secretsmanager_secret.database_url
    override_during = plan
    values = {
      arn = "arn:aws:secretsmanager:ap-southeast-2:123456789012:secret:db-url"
    }
  }

  override_resource {
    target          = aws_secretsmanager_secret.jwt_secret_key
    override_during = plan
    values = {
      arn = "arn:aws:secretsmanager:ap-southeast-2:123456789012:secret:jwt"
    }
  }

  override_resource {
    target          = aws_secretsmanager_secret.api_key_pepper
    override_during = plan
    values = {
      arn = "arn:aws:secretsmanager:ap-southeast-2:123456789012:secret:pepper"
    }
  }

  variables {
    environment              = "staging"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["203.0.113.10/32"]
    api_image_tag            = "1.2.3"
    worker_image_tag         = "1.2.2"
    migrate_image_tag        = "1.2.4"
  }

  assert {
    condition     = jsondecode(aws_ecs_task_definition.api[0].container_definitions)[0].image == "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/skin-cancer-ai-staging-api:1.2.3"
    error_message = "API task definition must resolve var.api_image_tag independently."
  }

  assert {
    condition     = contains(jsondecode(aws_ecs_task_definition.api[0].container_definitions)[0].environment, { name = "APP_VERSION", value = "1.2.3" })
    error_message = "API task definition must inject APP_VERSION matching var.api_image_tag."
  }

  assert {
    condition     = jsondecode(aws_ecs_task_definition.worker[0].container_definitions)[0].image == "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/skin-cancer-ai-staging-api:1.2.2"
    error_message = "Worker task definition must resolve var.worker_image_tag independently."
  }

  assert {
    condition     = jsondecode(aws_ecs_task_definition.migrate[0].container_definitions)[0].image == "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/skin-cancer-ai-staging-api:1.2.4"
    error_message = "Migration task definition must resolve var.migrate_image_tag independently."
  }
}

run "rejects_blank_api_image_tag" {
  command = plan

  variables {
    environment              = "staging"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["203.0.113.10/32"]
    api_image_tag            = "   "
  }

  expect_failures = [
    var.api_image_tag,
  ]
}

run "rejects_blank_worker_image_tag" {
  command = plan

  variables {
    environment              = "staging"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["203.0.113.10/32"]
    worker_image_tag         = ""
  }

  expect_failures = [
    var.worker_image_tag,
  ]
}

run "rejects_blank_migrate_image_tag" {
  command = plan

  variables {
    environment              = "staging"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["203.0.113.10/32"]
    migrate_image_tag        = "  "
  }

  expect_failures = [
    var.migrate_image_tag,
  ]
}

run "enables_ecs_circuit_breakers_and_safe_ecr_lifecycle" {
  command = plan

  override_resource {
    target          = aws_ecr_repository.api
    override_during = plan
    values = {
      repository_url = "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/skin-cancer-ai-staging-api"
    }
  }

  override_resource {
    target          = aws_s3_bucket.artifacts
    override_during = plan
    values = {
      bucket = "skin-cancer-ai-staging-research-123456789012-ap-southeast-2"
    }
  }

  override_resource {
    target          = aws_kms_key.platform
    override_during = plan
    values = {
      arn = "arn:aws:kms:ap-southeast-2:123456789012:key/11111111-1111-1111-1111-111111111111"
    }
  }

  override_resource {
    target          = aws_secretsmanager_secret.database_url
    override_during = plan
    values = {
      arn = "arn:aws:secretsmanager:ap-southeast-2:123456789012:secret:db"
    }
  }

  override_resource {
    target          = aws_secretsmanager_secret.jwt_secret_key
    override_during = plan
    values = {
      arn = "arn:aws:secretsmanager:ap-southeast-2:123456789012:secret:jwt"
    }
  }

  override_resource {
    target          = aws_secretsmanager_secret.api_key_pepper
    override_during = plan
    values = {
      arn = "arn:aws:secretsmanager:ap-southeast-2:123456789012:secret:pepper"
    }
  }

  variables {
    environment              = "staging"
    enable_ephemeral_runtime = true
    acm_certificate_arn      = ""
    alb_ingress_cidrs        = ["203.0.113.10/32"]
    api_desired_count        = 1
    worker_desired_count     = 0
  }

  assert {
    condition     = aws_ecs_service.api[0].deployment_circuit_breaker[0].enable == true && aws_ecs_service.api[0].deployment_circuit_breaker[0].rollback == true
    error_message = "API ECS service must enable deployment circuit breaker with automatic rollback."
  }

  assert {
    condition     = aws_ecs_service.worker[0].deployment_circuit_breaker[0].enable == true && aws_ecs_service.worker[0].deployment_circuit_breaker[0].rollback == true
    error_message = "Worker ECS service must enable deployment circuit breaker with automatic rollback."
  }

  assert {
    condition     = aws_ecs_service.worker[0].desired_count == 0
    error_message = "Worker desired_count must remain 0 unless explicitly overridden."
  }

  assert {
    condition = (
      length(jsondecode(aws_ecr_lifecycle_policy.api.policy).rules) == 2 &&
      jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[0].rulePriority == 1 &&
      jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[0].selection.tagStatus == "tagged" &&
      contains(jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[0].selection.tagPatternList, "*") &&
      jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[0].selection.countType == "imageCountMoreThan" &&
      jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[0].selection.countNumber >= 20 &&
      jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[1].rulePriority == 2 &&
      jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[1].selection.tagStatus == "untagged" &&
      jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[1].selection.countType == "imageCountMoreThan" &&
      jsondecode(aws_ecr_lifecycle_policy.api.policy).rules[1].selection.countNumber >= 100
    )
    error_message = "ECR lifecycle policy must separate tagged release retention (>=20) from untagged manifest cleanup (>=100) for OCI multi-manifest safety."
  }
}

resource "aws_sns_topic" "alarms" {
  count             = var.enable_ephemeral_runtime && trimspace(var.alarm_email) != "" ? 1 : 0
  name              = "${local.name_prefix}-alarms"
  kms_master_key_id = aws_kms_key.platform.arn
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.enable_ephemeral_runtime && trimspace(var.alarm_email) != "" ? 1 : 0
  topic_arn = aws_sns_topic.alarms[0].arn
  protocol  = "email"
  endpoint  = trimspace(var.alarm_email)
}

locals {
  alarm_actions = length(aws_sns_topic.alarms) > 0 ? [aws_sns_topic.alarms[0].arn] : []
}

resource "aws_cloudwatch_metric_alarm" "alb_5xx" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-alb-5xx"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 2
  metric_name         = "HTTPCode_Target_5XX_Count"
  namespace           = "AWS/ApplicationELB"
  period              = 60
  statistic           = "Sum"
  threshold           = 5
  treat_missing_data  = "notBreaching"
  alarm_description   = "API targets returning HTTP 5xx responses"
  alarm_actions       = local.alarm_actions

  dimensions = {
    LoadBalancer = aws_lb.api[0].arn_suffix
  }
}

resource "aws_cloudwatch_metric_alarm" "alb_unhealthy_hosts" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-alb-unhealthy-hosts"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 2
  metric_name         = "UnHealthyHostCount"
  namespace           = "AWS/ApplicationELB"
  period              = 60
  statistic           = "Maximum"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_description   = "One or more ECS API targets failed /ready health check"
  alarm_actions       = local.alarm_actions

  dimensions = {
    TargetGroup  = aws_lb_target_group.api[0].arn_suffix
    LoadBalancer = aws_lb.api[0].arn_suffix
  }
}

resource "aws_cloudwatch_metric_alarm" "api_memory_high" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-api-memory-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  metric_name         = "MemoryUtilization"
  namespace           = "AWS/ECS"
  period              = 60
  statistic           = "Average"
  threshold           = 80
  treat_missing_data  = "notBreaching"
  alarm_description   = "ECS API memory utilization above 80%"
  alarm_actions       = local.alarm_actions

  dimensions = {
    ClusterName = aws_ecs_cluster.main[0].name
    ServiceName = aws_ecs_service.api[0].name
  }
}

resource "aws_cloudwatch_metric_alarm" "worker_memory_high" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-worker-memory-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  metric_name         = "MemoryUtilization"
  namespace           = "AWS/ECS"
  period              = 60
  statistic           = "Average"
  threshold           = 80
  treat_missing_data  = "notBreaching"
  alarm_description   = "ECS Worker memory utilization above 80%"
  alarm_actions       = local.alarm_actions

  dimensions = {
    ClusterName = aws_ecs_cluster.main[0].name
    ServiceName = aws_ecs_service.worker[0].name
  }
}

resource "aws_cloudwatch_metric_alarm" "rds_cpu_high" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-rds-cpu-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  metric_name         = "CPUUtilization"
  namespace           = "AWS/RDS"
  period              = 60
  statistic           = "Average"
  threshold           = 80
  treat_missing_data  = "notBreaching"
  alarm_description   = "RDS PostgreSQL CPU utilization above 80%"
  alarm_actions       = local.alarm_actions

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.postgres[0].identifier
  }
}

resource "aws_cloudwatch_metric_alarm" "rds_low_storage" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-rds-low-storage"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 2
  metric_name         = "FreeStorageSpace"
  namespace           = "AWS/RDS"
  period              = 300
  statistic           = "Average"
  threshold           = 4294967296 # 4 GiB
  treat_missing_data  = "notBreaching"
  alarm_description   = "RDS PostgreSQL free storage dropped below 4 GiB"
  alarm_actions       = local.alarm_actions

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.postgres[0].identifier
  }
}

resource "aws_cloudwatch_metric_alarm" "alb_latency_p95_high" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-alb-latency-p95-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  metric_name         = "TargetResponseTime"
  namespace           = "AWS/ApplicationELB"
  period              = 60
  extended_statistic  = "p95"
  threshold           = 2.0
  treat_missing_data  = "notBreaching"
  alarm_description   = "ALB p95 target response time exceeded 2.0 seconds"
  alarm_actions       = local.alarm_actions

  dimensions = {
    TargetGroup  = aws_lb_target_group.api[0].arn_suffix
    LoadBalancer = aws_lb.api[0].arn_suffix
  }
}

resource "aws_cloudwatch_metric_alarm" "api_cpu_high" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-api-cpu-high"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 3
  metric_name         = "CPUUtilization"
  namespace           = "AWS/ECS"
  period              = 60
  statistic           = "Average"
  threshold           = 80
  treat_missing_data  = "notBreaching"
  alarm_description   = "ECS API CPU utilization above 80%"
  alarm_actions       = local.alarm_actions

  dimensions = {
    ClusterName = aws_ecs_cluster.main[0].name
    ServiceName = aws_ecs_service.api[0].name
  }
}

resource "aws_cloudwatch_metric_alarm" "alb_elb_5xx" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-alb-elb-5xx"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 2
  metric_name         = "HTTPCode_ELB_5XX_Count"
  namespace           = "AWS/ApplicationELB"
  period              = 60
  statistic           = "Sum"
  threshold           = 5
  treat_missing_data  = "notBreaching"
  alarm_description   = "ALB itself returning HTTP 5xx responses (e.g. target timeouts or capacity exhaustion)"
  alarm_actions       = local.alarm_actions

  dimensions = {
    LoadBalancer = aws_lb.api[0].arn_suffix
  }
}

resource "aws_cloudwatch_metric_alarm" "rds_connections_high" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-rds-connections-high"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 3
  metric_name         = "DatabaseConnections"
  namespace           = "AWS/RDS"
  period              = 60
  statistic           = "Average"
  threshold           = 70
  treat_missing_data  = "notBreaching"
  alarm_description   = "RDS PostgreSQL connections reached 70 (approaching db.t4g.micro connection limit)"
  alarm_actions       = local.alarm_actions

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.postgres[0].identifier
  }
}

resource "aws_cloudwatch_metric_alarm" "rds_freeable_memory_low" {
  count               = var.enable_ephemeral_runtime ? 1 : 0
  alarm_name          = "${local.name_prefix}-rds-freeable-memory-low"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 3
  metric_name         = "FreeableMemory"
  namespace           = "AWS/RDS"
  period              = 60
  statistic           = "Average"
  threshold           = 134217728 # 128 MiB
  treat_missing_data  = "notBreaching"
  alarm_description   = "RDS PostgreSQL freeable memory dropped below 128 MiB"
  alarm_actions       = local.alarm_actions

  dimensions = {
    DBInstanceIdentifier = aws_db_instance.postgres[0].identifier
  }
}

resource "aws_cloudwatch_metric_alarm" "api_running_tasks_low" {
  count               = var.enable_ephemeral_runtime && var.api_desired_count > 0 ? 1 : 0
  alarm_name          = "${local.name_prefix}-api-running-tasks-low"
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 2
  metric_name         = "RunningTaskCount"
  namespace           = "ECS/ContainerInsights"
  period              = 60
  statistic           = "Minimum"
  threshold           = var.api_desired_count
  treat_missing_data  = "breaching"
  alarm_description   = "ECS API running task count dropped below desired count"
  alarm_actions       = local.alarm_actions

  dimensions = {
    ClusterName = aws_ecs_cluster.main[0].name
    ServiceName = aws_ecs_service.api[0].name
  }
}
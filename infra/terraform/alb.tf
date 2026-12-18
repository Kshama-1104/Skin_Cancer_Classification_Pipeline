resource "aws_lb" "api" {
  count                      = var.enable_ephemeral_runtime ? 1 : 0
  name                       = "${local.name_prefix}-alb"
  internal                   = false
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.alb.id]
  subnets                    = aws_subnet.public[*].id
  drop_invalid_header_fields = true
  idle_timeout               = 60
}

resource "aws_lb_target_group" "api" {
  count                = var.enable_ephemeral_runtime ? 1 : 0
  name                 = "${local.name_prefix}-api-tg"
  port                 = 8000
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = aws_vpc.main.id
  deregistration_delay = 30

  health_check {
    enabled             = true
    path                = "/ready"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_listener" "http" {
  count             = var.enable_ephemeral_runtime ? 1 : 0
  load_balancer_arn = aws_lb.api[0].arn
  port              = 80
  protocol          = "HTTP"

  lifecycle {
    precondition {
      condition     = var.environment != "production" || local.has_acm_cert
      error_message = "Production ALB requires a valid acm_certificate_arn; plaintext HTTP exposure is prohibited in production."
    }

    precondition {
      condition = local.has_acm_cert || (
        var.environment != "production" &&
        alltrue([for cidr in var.alb_ingress_cidrs : tonumber(split("/", trimspace(cidr))[1]) >= 8])
      )
      error_message = "Plaintext HTTP ALB listener without acm_certificate_arn is allowed only in non-production environments with restricted alb_ingress_cidrs (prefix >= /8; wildcard 0.0.0.0/0 or ::/0 is forbidden)."
    }
  }

  dynamic "default_action" {
    for_each = local.has_acm_cert ? [1] : []
    content {
      type = "redirect"
      redirect {
        port        = "443"
        protocol    = "HTTPS"
        status_code = "HTTP_301"
      }
    }
  }

  dynamic "default_action" {
    for_each = local.has_acm_cert ? [] : [1]
    content {
      type             = "forward"
      target_group_arn = aws_lb_target_group.api[0].arn
    }
  }
}

resource "aws_lb_listener" "https" {
  count             = var.enable_ephemeral_runtime && local.has_acm_cert ? 1 : 0
  load_balancer_arn = aws_lb.api[0].arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api[0].arn
  }
}

data "aws_caller_identity" "current" {}

data "aws_iam_policy_document" "kms_platform" {
  statement {
    sid       = "EnableRootAccountPermissions"
    effect    = "Allow"
    actions   = ["kms:*"]
    resources = ["*"]

    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
  }

  statement {
    sid    = "AllowCloudWatchAlarmsUseForEncryptedSNS"
    effect = "Allow"
    actions = [
      "kms:Decrypt",
      "kms:GenerateDataKey*",
    ]
    resources = ["*"]

    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [data.aws_caller_identity.current.account_id]
    }
  }
}

resource "aws_kms_key" "platform" {
  description             = "KMS key for ${local.name_prefix} S3, RDS, Secrets Manager, and SNS Alarms"
  deletion_window_in_days = 14
  enable_key_rotation     = true
  policy                  = data.aws_iam_policy_document.kms_platform.json
}

resource "aws_kms_alias" "platform" {
  name          = "alias/${local.name_prefix}-key"
  target_key_id = aws_kms_key.platform.key_id
}

# Secrets Manager shells; populate JSON keys out-of-band before ECS service startup.
# Never store secret strings in Terraform tfvars or Git history.
resource "aws_secretsmanager_secret" "database_url" {
  name       = "${local.name_prefix}/database-url"
  kms_key_id = aws_kms_key.platform.arn
}

resource "aws_secretsmanager_secret" "jwt_secret_key" {
  name       = "${local.name_prefix}/jwt-secret-key"
  kms_key_id = aws_kms_key.platform.arn
}

resource "aws_secretsmanager_secret" "api_key_pepper" {
  name       = "${local.name_prefix}/api-key-pepper"
  kms_key_id = aws_kms_key.platform.arn
}

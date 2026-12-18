resource "aws_db_subnet_group" "main" {
  count      = var.enable_ephemeral_runtime ? 1 : 0
  name       = "${local.name_prefix}-db-subnets"
  subnet_ids = aws_subnet.private_db[*].id
}

resource "aws_db_parameter_group" "postgres16" {
  count  = var.enable_ephemeral_runtime ? 1 : 0
  name   = "${local.name_prefix}-pg16"
  family = "postgres16"

  parameter {
    name         = "rds.force_ssl"
    value        = "1"
    apply_method = "pending-reboot"
  }
}

resource "aws_db_instance" "postgres" {
  count                         = var.enable_ephemeral_runtime ? 1 : 0
  identifier                    = "${local.name_prefix}-pg"
  engine                        = "postgres"
  engine_version                = "16"
  instance_class                = var.rds_instance_class
  allocated_storage             = var.rds_allocated_storage
  storage_type                  = "gp3"
  storage_encrypted             = true
  kms_key_id                    = aws_kms_key.platform.arn
  db_name                       = "skin_cancer_api"
  username                      = "skincancer"
  manage_master_user_password   = true
  master_user_secret_kms_key_id = aws_kms_key.platform.arn
  db_subnet_group_name          = aws_db_subnet_group.main[0].name
  vpc_security_group_ids        = [aws_security_group.rds.id]
  parameter_group_name          = aws_db_parameter_group.postgres16[0].name
  publicly_accessible           = false
  multi_az                      = var.rds_multi_az
  backup_retention_period       = 7
  auto_minor_version_upgrade    = true
  deletion_protection           = var.rds_deletion_protection
  skip_final_snapshot           = !var.rds_deletion_protection
  final_snapshot_identifier     = var.rds_deletion_protection ? "${local.name_prefix}-final-snapshot" : null
}

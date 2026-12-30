terraform {
  required_version = ">= 1.9"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

variable "region" {
  type    = string
  default = "eu-west-2"
}

variable "alert_email" {
  description = "Where the budget alert goes."
  type        = string
  sensitive   = true
}

variable "monthly_budget_usd" {
  type    = number
  default = 2
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { project = "river-levels" }
  }
}

data "aws_caller_identity" "me" {}

locals {
  tables = jsondecode(file("${path.module}/tables.json"))
  bucket = "river-levels-${data.aws_caller_identity.me.account_id}"
}

resource "aws_budgets_budget" "monthly" {
  name         = "river-levels"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = { ACTUAL = 50, FORECASTED = 100 }
    content {
      comparison_operator        = "GREATER_THAN"
      notification_type          = notification.key
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      subscriber_email_addresses = [var.alert_email]
    }
  }
}

resource "aws_s3_bucket" "lake" {
  bucket     = local.bucket
  depends_on = [aws_budgets_budget.monthly]
}

resource "aws_s3_bucket_public_access_block" "lake" {
  bucket                  = aws_s3_bucket.lake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# River levels are rewritten when late readings arrive, so an overwrite can be undone for a month.
resource "aws_s3_bucket_versioning" "lake" {
  bucket = aws_s3_bucket.lake.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "lake" {
  bucket     = aws_s3_bucket.lake.id
  depends_on = [aws_s3_bucket_versioning.lake]

  rule {
    id     = "old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 2
    }
  }

  rule {
    id     = "query-results"
    status = "Enabled"
    filter {
      prefix = "athena/"
    }
    expiration {
      days = 7
    }
  }
}

resource "aws_glue_catalog_database" "lake" {
  name = "river_levels"
}

resource "aws_glue_catalog_table" "lake" {
  for_each      = local.tables
  database_name = aws_glue_catalog_database.lake.name
  name          = each.key
  table_type    = "EXTERNAL_TABLE"

  # Projection works the dates out from the path pattern, so no crawler has to find each new day.
  parameters = merge({ classification = "parquet", EXTERNAL = "TRUE" }, each.value.dated ? {
    "projection.enabled"        = "true"
    "projection.date.type"      = "date"
    "projection.date.format"    = "yyyy-MM-dd"
    "projection.date.range"     = "2026-09-01,NOW+1DAYS"
    "storage.location.template" = "s3://${aws_s3_bucket.lake.id}/lake/${each.key}/date=$${date}/"
  } : {})

  dynamic "partition_keys" {
    for_each = each.value.dated ? ["date"] : []
    content {
      name = partition_keys.value
      type = "string"
    }
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.lake.id}/lake/${each.key}/"
    input_format  = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"

    ser_de_info {
      serialization_library = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"
    }

    dynamic "columns" {
      for_each = each.value.columns
      content {
        name = columns.value.name
        type = columns.value.type
      }
    }
  }
}

resource "aws_athena_workgroup" "lake" {
  name          = "river-levels"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration = true
    bytes_scanned_cutoff_per_query  = 1073741824 # 1 GB, about half a US cent

    result_configuration {
      output_location = "s3://${aws_s3_bucket.lake.id}/athena/"
    }
  }
}

# The nightly upload can add and replace lake files, and nothing else.
resource "aws_iam_user" "upload" {
  name = "river-levels-upload"
}

resource "aws_iam_user_policy" "upload" {
  name = "lake-write"
  user = aws_iam_user.upload.name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Action    = "s3:ListBucket"
        Resource  = aws_s3_bucket.lake.arn
        Condition = { StringLike = { "s3:prefix" = "lake/*" } }
      },
      { Effect = "Allow", Action = "s3:PutObject", Resource = "${aws_s3_bucket.lake.arn}/lake/*" },
    ]
  })
}

output "bucket" {
  value = aws_s3_bucket.lake.id
}

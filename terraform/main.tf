# --------------------------------------------------------------------------
# NetSentinelAI — Infrastructure (AWS) — Cost-Optimized for POC
#
# Resources provisioned:
#   VPC  →  Public Subnet  →  Internet Gateway  →  Route Table
#   Security Group (SSH, HTTP/S, Grafana, Prometheus, ES)
#   EC2 t4g.medium Graviton (Ubuntu 22.04 ARM64) + Elastic IP
#   AWS Budget ($30/mo) + CloudWatch Billing Alarm + SNS email alert
# --------------------------------------------------------------------------

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

# --------------------------------------------------------------------------
# Data Sources
# --------------------------------------------------------------------------

# Ubuntu 22.04 LTS ARM64 AMI for Graviton instances — ~20% cheaper than x86.
data "aws_ami" "ubuntu_arm64" {
  most_recent = true
  owners      = ["099720109477"] # Canonical

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd/ubuntu-jammy-22.04-arm64-server-*"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }

  filter {
    name   = "architecture"
    values = ["arm64"]
  }
}

# --------------------------------------------------------------------------
# VPC
# --------------------------------------------------------------------------

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = "${var.project_name}-vpc" }
}

# --------------------------------------------------------------------------
# Internet Gateway
# --------------------------------------------------------------------------

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id

  tags = { Name = "${var.project_name}-igw" }
}

# --------------------------------------------------------------------------
# Public Subnet
# --------------------------------------------------------------------------

resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = var.public_subnet_cidr
  availability_zone       = var.availability_zone
  map_public_ip_on_launch = true

  tags = { Name = "${var.project_name}-public-subnet" }
}

# --------------------------------------------------------------------------
# Route Table  →  Associate with Public Subnet
# --------------------------------------------------------------------------

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }

  tags = { Name = "${var.project_name}-public-rt" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# --------------------------------------------------------------------------
# Security Group
# --------------------------------------------------------------------------

resource "aws_security_group" "netsentinel" {
  name        = "${var.project_name}-sg"
  description = "Allow SSH, HTTP/S, Grafana, Prometheus, and Elasticsearch"
  vpc_id      = aws_vpc.main.id

  ingress {
    description = "SSH"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = var.allowed_ssh_cidrs
  }

  ingress {
    description = "HTTP"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = var.allowed_web_cidrs
  }

  ingress {
    description = "HTTPS"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.allowed_web_cidrs
  }

  ingress {
    description = "Grafana"
    from_port   = 3000
    to_port     = 3000
    protocol    = "tcp"
    cidr_blocks = var.allowed_web_cidrs
  }

  ingress {
    description = "Prometheus"
    from_port   = 9090
    to_port     = 9090
    protocol    = "tcp"
    cidr_blocks = var.allowed_web_cidrs
  }

  ingress {
    description = "Elasticsearch"
    from_port   = 9200
    to_port     = 9200
    protocol    = "tcp"
    cidr_blocks = var.allowed_web_cidrs
  }

  egress {
    description = "All outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${var.project_name}-sg" }
}

# --------------------------------------------------------------------------
# EC2 Instance — Graviton ARM64 (t4g = ~20% cheaper than t3)
# --------------------------------------------------------------------------

resource "aws_instance" "app_server" {
  ami                    = data.aws_ami.ubuntu_arm64.id
  instance_type          = var.instance_type
  key_name               = var.key_name
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.netsentinel.id]

  credit_specification {
    cpu_credits = "standard" # avoid surprise unlimited-mode charges
  }

  root_block_device {
    volume_size           = var.root_volume_size
    volume_type           = "gp3"
    iops                  = var.ebs_iops       # gp3 baseline 3000 IOPS (free)
    throughput            = var.ebs_throughput # gp3 baseline 125 MiB/s (free)
    encrypted             = true
    delete_on_termination = true
  }

  user_data = <<-CLOUDINIT
    #!/bin/bash
    set -euo pipefail
    apt-get update -y
    apt-get install -y python3 python3-pip
  CLOUDINIT

  metadata_options {
    http_tokens   = "required"
    http_endpoint = "enabled"
  }

  tags = { Name = "${var.project_name}-app-server" }
}

# --------------------------------------------------------------------------
# Elastic IP
# --------------------------------------------------------------------------

resource "aws_eip" "app_server" {
  instance = aws_instance.app_server.id
  domain   = "vpc"

  tags = { Name = "${var.project_name}-eip" }
}

# ==========================================================================
# COST CONTROLS
# ==========================================================================

# --------------------------------------------------------------------------
# SNS Topic for billing alerts
# --------------------------------------------------------------------------

resource "aws_sns_topic" "billing_alerts" {
  name = "${var.project_name}-billing-alerts"
}

resource "aws_sns_topic_subscription" "billing_email" {
  topic_arn = aws_sns_topic.billing_alerts.arn
  protocol  = "email"
  endpoint  = var.billing_alert_email
}

# --------------------------------------------------------------------------
# AWS Budget — hard ceiling visibility at $30/month
# --------------------------------------------------------------------------

resource "aws_budgets_budget" "monthly" {
  name         = "${var.project_name}-monthly-budget"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_limit
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_filter {
    name   = "TagKeyValue"
    values = ["user:Project$${var.project_name}"]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 50
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.billing_alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.billing_alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.billing_alert_email]
  }
}

# --------------------------------------------------------------------------
# CloudWatch Billing Alarm — fires when EstimatedCharges > $25
#
# IMPORTANT: Billing metrics only publish to us-east-1 regardless of your
# deployment region.  If you deploy to another region, you must create a
# separate provider aliased to us-east-1 for this alarm.
# --------------------------------------------------------------------------

resource "aws_cloudwatch_metric_alarm" "billing" {
  alarm_name          = "${var.project_name}-billing-alarm"
  alarm_description   = "Estimated monthly charges exceed $${var.billing_alarm_threshold}"
  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  metric_name         = "EstimatedCharges"
  namespace           = "AWS/Billing"
  period              = 21600 # 6 hours (billing metric granularity)
  statistic           = "Maximum"
  threshold           = var.billing_alarm_threshold
  treat_missing_data  = "notBreaching"

  dimensions = {
    Currency = "USD"
  }

  alarm_actions = [aws_sns_topic.billing_alerts.arn]
  ok_actions    = [aws_sns_topic.billing_alerts.arn]

  tags = { Name = "${var.project_name}-billing-alarm" }
}

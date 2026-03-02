# --------------------------------------------------------------------------
# NetSentinelAI — Terraform Variables (Cost-Optimized)
# --------------------------------------------------------------------------

variable "aws_region" {
  description = "AWS region to deploy into"
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Project identifier used for naming and tagging all resources"
  type        = string
  default     = "netsentinel"
}

variable "environment" {
  description = "Deployment environment (dev, staging, prod)"
  type        = string
  default     = "dev"
}

# ---- Networking ----

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidr" {
  description = "CIDR block for the public subnet"
  type        = string
  default     = "10.0.1.0/24"
}

variable "availability_zone" {
  description = "AZ for the public subnet and EC2 instance"
  type        = string
  default     = "us-east-1a"
}

# ---- Compute (Graviton ARM64) ----

variable "instance_type" {
  description = "EC2 instance type — t4g (Graviton ARM64) is ~20%% cheaper than t3 (x86)"
  type        = string
  default     = "t4g.medium"
}

variable "key_name" {
  description = "Name of an existing EC2 key pair for SSH access"
  type        = string
}

variable "root_volume_size" {
  description = "Root EBS volume size in GiB (gp3)"
  type        = number
  default     = 20
}

variable "ebs_iops" {
  description = "gp3 provisioned IOPS (3000 is the free baseline)"
  type        = number
  default     = 3000
}

variable "ebs_throughput" {
  description = "gp3 provisioned throughput in MiB/s (125 is the free baseline)"
  type        = number
  default     = 125
}

# ---- Access Control ----

variable "allowed_ssh_cidrs" {
  description = "CIDR blocks allowed to SSH into the instance (restrict in production)"
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "allowed_web_cidrs" {
  description = "CIDR blocks allowed to reach HTTP/HTTPS and Grafana"
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

# ---- FinOps / Cost Controls ----

variable "billing_alert_email" {
  description = "Email address for budget and billing alarm notifications"
  type        = string
}

variable "monthly_budget_limit" {
  description = "AWS Budget hard limit in USD"
  type        = string
  default     = "30"
}

variable "billing_alarm_threshold" {
  description = "CloudWatch billing alarm fires above this USD amount"
  type        = number
  default     = 25
}

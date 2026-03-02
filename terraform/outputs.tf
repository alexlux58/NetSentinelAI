# --------------------------------------------------------------------------
# NetSentinelAI — Terraform Outputs
# --------------------------------------------------------------------------

output "vpc_id" {
  description = "ID of the provisioned VPC"
  value       = aws_vpc.main.id
}

output "public_subnet_id" {
  description = "ID of the public subnet"
  value       = aws_subnet.public.id
}

output "security_group_id" {
  description = "ID of the application security group"
  value       = aws_security_group.netsentinel.id
}

output "instance_id" {
  description = "EC2 instance ID"
  value       = aws_instance.app_server.id
}

output "instance_type" {
  description = "EC2 instance type in use"
  value       = aws_instance.app_server.instance_type
}

output "instance_architecture" {
  description = "CPU architecture (arm64 = Graviton)"
  value       = data.aws_ami.ubuntu_arm64.architecture
}

output "instance_public_ip" {
  description = "Public IP of the EC2 instance (use for Ansible inventory and browser access)"
  value       = aws_eip.app_server.public_ip
}

output "instance_public_dns" {
  description = "Public DNS of the EC2 instance"
  value       = aws_eip.app_server.public_dns
}

output "ssh_connection_string" {
  description = "Ready-to-use SSH command"
  value       = "ssh -i ~/.ssh/${var.key_name}.pem ubuntu@${aws_eip.app_server.public_ip}"
}

# ---- Cost Controls ----

output "budget_name" {
  description = "AWS Budget name"
  value       = aws_budgets_budget.monthly.name
}

output "billing_alarm_arn" {
  description = "CloudWatch billing alarm ARN"
  value       = aws_cloudwatch_metric_alarm.billing.arn
}

output "sns_topic_arn" {
  description = "SNS topic for billing alerts (confirm the subscription email)"
  value       = aws_sns_topic.billing_alerts.arn
}

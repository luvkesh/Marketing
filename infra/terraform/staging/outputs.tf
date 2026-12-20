output "certificate_validation" {
  description = "DNS records to add so that ACM issues the certificate (empty when certificate_arn was given)."
  value = var.certificate_arn != "" ? [] : [
    for o in aws_acm_certificate.web[0].domain_validation_options : {
      name  = o.resource_record_name
      type  = o.resource_record_type
      value = o.resource_record_value
    }
  ]
}

output "load_balancer_dns_name" {
  description = "Point a CNAME for domain_name at this."
  value       = aws_lb.web.dns_name
}

output "ecr_repositories" {
  value = { for k, r in aws_ecr_repository.app : k => r.repository_url }
}

output "cluster" {
  value = aws_ecs_cluster.main.name
}

output "uploads_bucket" {
  value = aws_s3_bucket.uploads.bucket
}

output "migrate_network" {
  description = "Subnets and security group the deploy workflow runs the migrate task in."
  value = {
    subnets         = aws_subnet.private[*].id
    security_groups = [aws_security_group.api.id]
  }
}

output "guide_videos_bucket" {
  description = "Where the Videos workflow puts the explainer and Academy videos."
  value       = aws_s3_bucket.guide_videos.bucket
}

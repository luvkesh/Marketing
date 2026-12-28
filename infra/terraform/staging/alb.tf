# Only the web app is public. The API is reached by the web server inside the VPC.
resource "aws_lb" "web" {
  name                       = var.name
  load_balancer_type         = "application"
  internal                   = false
  subnets                    = aws_subnet.public[*].id
  security_groups            = [aws_security_group.alb.id]
  drop_invalid_header_fields = true
  enable_deletion_protection = true
}

resource "aws_lb_target_group" "web" {
  name                 = "${var.name}-web"
  port                 = 3000
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = aws_vpc.main.id
  deregistration_delay = 30
  health_check {
    path    = "/"
    matcher = "200-399"
  }
}

resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.web.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = local.certificate_arn
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.web.arn
  }
}

# A request for an old host name (previous_domain_names) goes on to the same path and query at
# domain_name. The default action above serves everything else.
resource "aws_lb_listener_rule" "previous_domains" {
  count        = length(var.previous_domain_names) > 0 ? 1 : 0
  listener_arn = aws_lb_listener.https.arn
  priority     = 10
  condition {
    host_header { values = var.previous_domain_names }
  }
  action {
    type = "redirect"
    redirect {
      host        = var.domain_name
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.web.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

# --- certificate -----------------------------------------------------------------------------
# Requested here unless certificate_arn is given. DNS validation: the records are an output;
# the listener waits until ACM has issued the certificate.
resource "aws_acm_certificate" "web" {
  count                     = var.certificate_arn == "" ? 1 : 0
  domain_name               = var.domain_name
  subject_alternative_names = var.previous_domain_names
  validation_method         = "DNS"
  lifecycle { create_before_destroy = true }
}

resource "aws_acm_certificate_validation" "web" {
  count           = var.certificate_arn == "" ? 1 : 0
  certificate_arn = aws_acm_certificate.web[0].arn
  timeouts { create = "2h" }
}

locals {
  certificate_arn = var.certificate_arn != "" ? var.certificate_arn : aws_acm_certificate_validation.web[0].certificate_arn
}

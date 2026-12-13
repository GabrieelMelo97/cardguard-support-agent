variable "billing_account" {
  type        = string
  default     = ""
  description = "Optional GCP Billing Account ID to enable FinOps Budget Alerts."
}

variable "project_number" {
  type        = string
  default     = ""
  description = "Optional GCP project number for budget scope."
}

variable "project_name" {
  type = string
}

variable "environment" {
  type = string
}

variable "monthly_budget_usd" {
  type    = number
  default = 25
}

resource "google_billing_budget" "monthly_guardrail" {
  count           = var.billing_account != "" && var.project_number != "" ? 1 : 0
  billing_account = var.billing_account
  display_name    = "${var.project_name}-${var.environment}-monthly-budget"

  budget_filter {
    projects = ["projects/${var.project_number}"]
  }

  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.monthly_budget_usd)
    }
  }

  threshold_rules {
    threshold_percent = 0.5
  }

  threshold_rules {
    threshold_percent = 0.8
  }

  threshold_rules {
    threshold_percent = 1.0
  }
}

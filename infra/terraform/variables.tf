variable "project" {
  description = "Project name, used for resource names and the Project tag."
  type        = string
  default     = "carbon-aware-scheduler"
}

variable "environment" {
  description = "Deployment environment (dev, prod)."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "prod"], var.environment)
    error_message = "environment must be dev or prod."
  }
}

variable "region" {
  description = "AWS region."
  type        = string
  default     = "eu-west-1"
}

variable "allowed_origins" {
  description = "CORS origins allowed to call the API."
  type        = list(string)
  default     = ["*"]
}

variable "log_retention_days" {
  description = "CloudWatch log retention for the Lambda function."
  type        = number
  default     = 14
}

variable "max_concurrency" {
  description = "Reserved concurrency cap for the Lambda (cost and abuse guard)."
  type        = number
  default     = 5
}

variable "throttle_rate" {
  description = "API Gateway steady-state requests per second."
  type        = number
  default     = 10
}

variable "throttle_burst" {
  description = "API Gateway burst limit."
  type        = number
  default     = 20
}

variable "monthly_budget_usd" {
  description = "Monthly cost budget for resources tagged with this project."
  type        = string
  default     = "5"
}

variable "budget_email" {
  description = "Email for budget alerts. Leave empty to skip creating the budget."
  type        = string
  default     = ""
}

variable "project_id" { type = string }
variable "region" {
  type    = string
  default = "us-central1"
}
variable "billing_account" {
  type        = string
  description = "Billing account id, for the budget."
}
variable "github_repo" {
  type        = string
  description = "owner/name allowed to authenticate through Workload Identity Federation."
}
variable "alert_email" { type = string }
variable "budget_amount" {
  type    = number
  default = 20
}
variable "budget_currency" {
  type    = string
  default = "GBP"
}
variable "image" {
  type        = string
  description = "Container image for the API, batch jobs and stream services."
}
variable "alert_webhook_secret" {
  type        = string
  default     = ""
  description = "Secret Manager secret id holding the Slack/Discord webhook URL (optional)."
}
variable "stream_enabled" {
  type        = bool
  default     = false
  description = "Create the per-minute poller schedule. Off until v1 is finished."
}

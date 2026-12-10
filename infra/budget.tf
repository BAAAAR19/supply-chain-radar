resource "google_monitoring_notification_channel" "email" {
  display_name = "radar alerts"
  type         = "email"
  labels       = { email_address = var.alert_email }
}

resource "google_billing_budget" "radar" {
  billing_account = var.billing_account
  display_name    = "radar"
  budget_filter {
    projects = ["projects/${data.google_project.this.number}"]
    # Count spend before credits, so alerts fire while free-trial credit is paying.
    credit_types_treatment = "EXCLUDE_ALL_CREDITS"
  }
  amount {
    specified_amount {
      currency_code = var.budget_currency
      units         = tostring(var.budget_amount)
    }
  }
  dynamic "threshold_rules" {
    for_each = [0.25, 0.5, 0.9]
    content { threshold_percent = threshold_rules.value }
  }
  all_updates_rule {
    monitoring_notification_channels = [google_monitoring_notification_channel.email.id]
    disable_default_iam_recipients   = false
  }
}

# Custom daily query quota (plan: ~1 TB/day). Free-trial projects cannot lower it
# ("Quota is not adjustable"); there the byte caps in common/bq.py and ~/.bigqueryrc do the job.
# Uncomment on a paid project (needs the google-beta provider):
# resource "google_service_usage_consumer_quota_override" "bq_daily" {
#   provider       = google-beta
#   service        = "bigquery.googleapis.com"
#   metric         = urlencode("bigquery.googleapis.com/quota/query/usage")
#   limit          = urlencode("/d/project")
#   override_value = "1048576" # MiB = 1 TiB/day
#   force          = true
# }

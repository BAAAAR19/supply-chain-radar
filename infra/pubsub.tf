resource "google_pubsub_topic" "new_releases" {
  name                       = "new-releases"
  message_retention_duration = "86400s"
}

resource "google_pubsub_topic" "dead_letter" {
  name = "new-releases-dead-letter"
}

resource "google_pubsub_subscription" "scorer_push" {
  name                 = "new-releases-scorer"
  topic                = google_pubsub_topic.new_releases.id
  ack_deadline_seconds = 120
  push_config {
    push_endpoint = "${google_cloud_run_v2_service.scorer.uri}/pubsub"
    oidc_token { service_account_email = google_service_account.sa["stream"].email }
  }
  # The plan asks for 3 attempts; Pub/Sub's minimum is 5.
  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.dead_letter.id
    max_delivery_attempts = 5
  }
  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "300s"
  }
}

resource "google_pubsub_subscription" "dead_letter_hold" {
  name                       = "new-releases-dead-letter-hold"
  topic                      = google_pubsub_topic.dead_letter.id
  message_retention_duration = "604800s"
}

data "google_project" "this" {}

# Pub/Sub's own agent must be able to forward to the dead-letter topic and ack the original.
resource "google_pubsub_topic_iam_member" "dlq_publisher" {
  topic  = google_pubsub_topic.dead_letter.name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

resource "google_pubsub_subscription_iam_member" "dlq_subscriber" {
  subscription = google_pubsub_subscription.scorer_push.name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

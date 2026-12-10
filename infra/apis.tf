locals {
  apis = [
    "bigquery.googleapis.com", "bigquerystorage.googleapis.com", "storage.googleapis.com",
    "run.googleapis.com", "cloudscheduler.googleapis.com", "workflows.googleapis.com",
    "pubsub.googleapis.com", "artifactregistry.googleapis.com", "iam.googleapis.com",
    "iamcredentials.googleapis.com", "sts.googleapis.com", "monitoring.googleapis.com",
    "logging.googleapis.com", "billingbudgets.googleapis.com", "secretmanager.googleapis.com",
  ]
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}

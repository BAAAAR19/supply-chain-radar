locals {
  service_accounts = {
    api    = "Risk-report API: reads the scores Parquet only."
    batch  = "Monthly ingest, dbt, graph and scoring jobs."
    stream = "v2 poller and scorer."
    ci     = "GitHub Actions: CI dbt builds in ci_* datasets."
    deploy = "GitHub Actions: build and deploy on merge to main."
    sched  = "Cloud Scheduler: invokes Workflows and the poller job."
  }
}

resource "google_service_account" "sa" {
  for_each     = local.service_accounts
  account_id   = "radar-${each.key}"
  display_name = each.value
}

# --- least-privilege grants -----------------------------------------------------------------
resource "google_storage_bucket_iam_member" "api_read" {
  bucket = google_storage_bucket.radar.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.sa["api"].email}"
}

resource "google_project_iam_member" "batch" {
  for_each = toset(["roles/bigquery.jobUser", "roles/bigquery.readSessionUser"])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.sa["batch"].email}"
}

resource "google_bigquery_dataset_iam_member" "batch_write" {
  for_each   = toset(["raw", "staging", "intermediate", "marts", "graph", "live_intermediate", "live_marts", "serving", "monitoring"])
  dataset_id = google_bigquery_dataset.ds[each.value].dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.sa["batch"].email}"
}

resource "google_storage_bucket_iam_member" "batch_bucket" {
  bucket = google_storage_bucket.radar.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.sa["batch"].email}"
}

resource "google_project_iam_member" "stream_jobuser" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.sa["stream"].email}"
}

resource "google_bigquery_dataset_iam_member" "stream_write" {
  dataset_id = google_bigquery_dataset.ds["stream"].dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.sa["stream"].email}"
}

resource "google_pubsub_topic_iam_member" "stream_publish" {
  topic  = google_pubsub_topic.new_releases.name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:${google_service_account.sa["stream"].email}"
}

resource "google_storage_bucket_iam_member" "stream_samples" {
  bucket = google_storage_bucket.samples.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.sa["stream"].email}"
}

resource "google_storage_bucket_iam_member" "stream_state" {
  bucket = google_storage_bucket.radar.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.sa["stream"].email}"
}

resource "google_project_iam_member" "ci" {
  for_each = toset(["roles/bigquery.jobUser"])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.sa["ci"].email}"
}

resource "google_bigquery_dataset_iam_member" "ci_write" {
  for_each   = toset(["ci_staging", "ci_intermediate", "ci_marts"])
  dataset_id = google_bigquery_dataset.ds[each.value].dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.sa["ci"].email}"
}

resource "google_bigquery_dataset_iam_member" "ci_read" {
  for_each   = toset(["raw_fixture", "graph_fixture"])
  dataset_id = google_bigquery_dataset.ds[each.value].dataset_id
  role       = "roles/bigquery.dataViewer"
  member     = "serviceAccount:${google_service_account.sa["ci"].email}"
}

resource "google_project_iam_member" "deploy" {
  for_each = toset(["roles/run.developer", "roles/artifactregistry.writer"])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.sa["deploy"].email}"
}

resource "google_service_account_iam_member" "deploy_actas" {
  for_each           = toset(["api", "batch", "stream"])
  service_account_id = google_service_account.sa[each.value].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.sa["deploy"].email}"
}

# --- Workload Identity Federation for GitHub Actions -----------------------------------------
resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  display_name                       = "GitHub OIDC"
  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
  }
  attribute_condition = "assertion.repository == '${var.github_repo}'"
  oidc { issuer_uri = "https://token.actions.githubusercontent.com" }
}

resource "google_service_account_iam_member" "wif_ci" {
  service_account_id = google_service_account.sa["ci"].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repo}"
}

# Only main may deploy.
resource "google_service_account_iam_member" "wif_deploy" {
  service_account_id = google_service_account.sa["deploy"].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.ref/refs/heads/main"
}

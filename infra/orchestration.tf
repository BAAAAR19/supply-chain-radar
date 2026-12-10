resource "google_workflows_workflow" "monthly" {
  name            = "radar-monthly"
  region          = var.region
  service_account = google_service_account.sa["batch"].email
  source_contents = templatefile("${path.module}/workflows/monthly.yaml", {
    project = var.project_id
    region  = var.region
  })
}

resource "google_cloud_scheduler_job" "monthly" {
  name      = "radar-monthly"
  region    = var.region
  schedule  = "0 6 3 * *" # 06:00 on the 3rd: the previous month is complete in every source
  time_zone = "Etc/UTC"
  http_target {
    http_method = "POST"
    uri         = "https://workflowexecutions.googleapis.com/v1/${google_workflows_workflow.monthly.id}/executions"
    oauth_token { service_account_email = google_service_account.sa["sched"].email }
  }
}

resource "google_cloud_scheduler_job" "poller" {
  count     = var.stream_enabled ? 1 : 0
  name      = "radar-poller"
  region    = var.region
  schedule  = "* * * * *"
  time_zone = "Etc/UTC"
  http_target {
    http_method = "POST"
    uri         = "https://${var.region}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${var.project_id}/jobs/${google_cloud_run_v2_job.poller.name}:run"
    oauth_token { service_account_email = google_service_account.sa["sched"].email }
  }
}

resource "google_project_iam_member" "sched" {
  for_each = toset(["roles/workflows.invoker", "roles/run.invoker"])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.sa["sched"].email}"
}

resource "google_project_iam_member" "workflow_runs_jobs" {
  project = var.project_id
  role    = "roles/run.developer"
  member  = "serviceAccount:${google_service_account.sa["batch"].email}"
}

locals {
  datasets = {
    raw               = "Owned extracts of public sources (Phase 1)."
    staging           = "dbt staging views and the parsed releases table."
    intermediate      = "dbt point-in-time feature families."
    marts             = "features_snapshot, labels, training_set."
    graph             = "Dependency-graph node metrics per snapshot."
    live_intermediate = "Feature families for the live scoring date."
    live_marts        = "features_snapshot for the live scoring date."
    serving           = "package_risk: monthly scores."
    stream            = "release_scores from the v2 streaming scorer."
    monitoring        = "Cost, freshness and drift tables."
    raw_fixture       = "Small sample of raw for CI dbt builds."
    graph_fixture     = "Small sample of graph metrics for CI dbt builds."
    ci_staging        = "CI build outputs."
    ci_intermediate   = "CI build outputs."
    ci_marts          = "CI build outputs."
  }
}

resource "google_bigquery_dataset" "ds" {
  for_each    = local.datasets
  dataset_id  = each.key
  location    = "US"
  description = each.value
  labels      = { app = "radar" }
  # CI datasets are disposable.
  default_table_expiration_ms = startswith(each.key, "ci_") ? 7 * 24 * 3600 * 1000 : null
  depends_on                  = [google_project_service.apis]
}

resource "google_bigquery_table" "release_scores" {
  dataset_id          = google_bigquery_dataset.ds["stream"].dataset_id
  table_id            = "release_scores"
  deletion_protection = true
  time_partitioning {
    type  = "DAY"
    field = "scored_at"
  }
  clustering = ["package"]
  schema     = file("${path.module}/../stream/release_scores_schema.json")
}

# Daily cost by phase/component label (monitoring/cost_by_label.sql), as a scheduled query.
resource "google_bigquery_data_transfer_config" "cost_by_label" {
  display_name           = "radar cost by label"
  data_source_id         = "scheduled_query"
  location               = "US"
  schedule               = "every day 06:00"
  destination_dataset_id = google_bigquery_dataset.ds["monitoring"].dataset_id
  params = {
    destination_table_name_template = "daily_cost"
    write_disposition               = "WRITE_TRUNCATE"
    query                           = file("${path.module}/../monitoring/cost_by_label.sql")
  }
  service_account_name = google_service_account.sa["batch"].email
}

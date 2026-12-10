resource "google_cloud_run_v2_service" "api" {
  name     = "radar-api"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"
  template {
    service_account = google_service_account.sa["api"].email
    scaling {
      min_instance_count = 0
      max_instance_count = 2
    }
    containers {
      image = var.image
      resources {
        limits            = { cpu = "1", memory = "1Gi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      env {
        name  = "SCORES_PATH"
        value = "gs://${google_storage_bucket.radar.name}/serving/package_risk/latest.parquet"
      }
    }
  }
}

# The page is public by design (Phase 4). Remove this block to keep it private.
resource "google_cloud_run_v2_service_iam_member" "api_public" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_job" "batch" {
  for_each = {
    ingest = ["python", "-m", "ingest.monthly"]
    dbt    = ["sh", "-c", "cd dbt && dbt build --target prod --exclude labels+ training_set"]
    score  = ["python", "-m", "serving.score"]
  }
  name     = "radar-${each.key}"
  location = var.region
  template {
    template {
      service_account = google_service_account.sa["batch"].email
      timeout         = "3600s"
      max_retries     = 1
      containers {
        image   = var.image
        command = each.value
        env {
          name  = "RADAR_PROJECT"
          value = var.project_id
        }
        env {
          name  = "DBT_PROFILES_DIR"
          value = "."
        }
        resources { limits = { cpu = "2", memory = "4Gi" } }
      }
    }
  }
}

# --- v2 streaming -------------------------------------------------------------------------
resource "google_cloud_run_v2_job" "poller" {
  name     = "radar-poller"
  location = var.region
  template {
    template {
      service_account = google_service_account.sa["stream"].email
      timeout         = "50s"
      max_retries     = 0
      containers {
        image   = var.image
        command = ["python", "-m", "stream.poller"]
        env {
          name  = "RADAR_PROJECT"
          value = var.project_id
        }
        env {
          name  = "STATE_URI"
          value = "gs://${google_storage_bucket.radar.name}/stream/seen.json"
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service" "scorer" {
  name     = "radar-stream-scorer"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  template {
    service_account = google_service_account.sa["stream"].email
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    # Egress goes through a VPC whose firewall only allows pypi.org / files.pythonhosted.org
    # (see network.tf); the analyser never runs package code.
    vpc_access {
      network_interfaces {
        network    = google_compute_network.stream.id
        subnetwork = google_compute_subnetwork.stream.id
      }
      egress = "ALL_TRAFFIC"
    }
    containers {
      image   = var.image
      command = ["uvicorn", "stream.scorer:app", "--host", "0.0.0.0", "--port", "8080"]
      env {
        name  = "RADAR_PROJECT"
        value = var.project_id
      }
      dynamic "env" {
        for_each = var.alert_webhook_secret == "" ? [] : [1]
        content {
          name = "ALERT_WEBHOOK_URL"
          value_source {
            secret_key_ref {
              secret  = var.alert_webhook_secret
              version = "latest"
            }
          }
        }
      }
      resources { limits = { cpu = "1", memory = "1Gi" } }
    }
  }
}

resource "google_cloud_run_v2_service_iam_member" "scorer_push" {
  name     = google_cloud_run_v2_service.scorer.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.sa["stream"].email}"
}

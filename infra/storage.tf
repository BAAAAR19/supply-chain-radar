resource "google_storage_bucket" "radar" {
  name                        = "${var.project_id}-radar"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning { enabled = true }
  lifecycle_rule {
    condition { age = 30 }
    action { type = "Delete" }
  }
  lifecycle_rule {
    condition {
      num_newer_versions = 3
      with_state         = "ARCHIVED"
    }
    action { type = "Delete" }
  }
}

# Malicious-package samples for the v2 code model: locked down, encrypted at rest by default,
# readable only by the stream service account.
resource "google_storage_bucket" "samples" {
  name                        = "${var.project_id}-radar-samples"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
}

resource "google_artifact_registry_repository" "radar" {
  location      = var.region
  repository_id = "radar"
  format        = "DOCKER"
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions { keep_count = 5 }
  }
}

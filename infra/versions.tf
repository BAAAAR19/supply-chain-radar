terraform {
  required_version = ">= 1.6"
  required_providers {
    google = { source = "hashicorp/google", version = ">= 5.30, < 7.0" }
  }
  # Use a GCS backend once the bucket exists:
  # backend "gcs" { bucket = "<project>-tfstate" prefix = "radar" }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

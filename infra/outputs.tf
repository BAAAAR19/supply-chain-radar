output "api_url" { value = google_cloud_run_v2_service.api.uri }
output "bucket" { value = google_storage_bucket.radar.name }
output "wif_provider" { value = google_iam_workload_identity_pool_provider.github.name }
output "ci_service_account" { value = google_service_account.sa["ci"].email }
output "deploy_service_account" { value = google_service_account.sa["deploy"].email }

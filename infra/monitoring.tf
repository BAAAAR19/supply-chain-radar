resource "google_monitoring_alert_policy" "stream_backlog" {
  display_name = "radar: stream backlog older than 15 minutes"
  combiner     = "OR"
  conditions {
    display_name = "oldest unacked message age"
    condition_threshold {
      filter          = "resource.type = \"pubsub_subscription\" AND resource.labels.subscription_id = \"${google_pubsub_subscription.scorer_push.name}\" AND metric.type = \"pubsub.googleapis.com/subscription/oldest_unacked_message_age\""
      comparison      = "COMPARISON_GT"
      threshold_value = 900
      duration        = "300s"
      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_MAX"
      }
    }
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
}

resource "google_monitoring_alert_policy" "api_errors" {
  display_name = "radar: API 5xx rate over 1%"
  combiner     = "OR"
  conditions {
    display_name = "5xx share of requests"
    condition_monitoring_query_language {
      query    = <<-EOT
        fetch cloud_run_revision
        | metric 'run.googleapis.com/request_count'
        | filter resource.service_name == '${google_cloud_run_v2_service.api.name}'
        | align rate(5m)
        | group_by [], [errors: sum(if(metric.response_code_class == '5xx', val(), 0.0)), total: sum(val())]
        | value [ratio: errors / total]
        | condition ratio > 0.01
      EOT
      duration = "300s"
    }
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
}

resource "google_monitoring_alert_policy" "dead_letters" {
  display_name = "radar: messages in the dead-letter topic"
  combiner     = "OR"
  conditions {
    display_name = "dead-letter backlog"
    condition_threshold {
      filter          = "resource.type = \"pubsub_subscription\" AND resource.labels.subscription_id = \"${google_pubsub_subscription.dead_letter_hold.name}\" AND metric.type = \"pubsub.googleapis.com/subscription/num_undelivered_messages\""
      comparison      = "COMPARISON_GT"
      threshold_value = 0
      duration        = "0s"
      aggregations {
        alignment_period   = "300s"
        per_series_aligner = "ALIGN_MAX"
      }
    }
  }
  notification_channels = [google_monitoring_notification_channel.email.id]
}

resource "google_monitoring_dashboard" "radar" {
  dashboard_json = file("${path.module}/../monitoring/dashboard.json")
}

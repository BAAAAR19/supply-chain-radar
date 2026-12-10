# Locked-down network for the stream scorer: deny all egress except PyPI over HTTPS.
resource "google_compute_network" "stream" {
  name                    = "radar-stream"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "stream" {
  name                     = "radar-stream"
  network                  = google_compute_network.stream.id
  ip_cidr_range            = "10.8.0.0/28"
  region                   = var.region
  private_ip_google_access = true
}

resource "google_compute_firewall" "deny_all_egress" {
  name               = "radar-stream-deny-egress"
  network            = google_compute_network.stream.name
  direction          = "EGRESS"
  priority           = 65000
  destination_ranges = ["0.0.0.0/0"]
  deny { protocol = "all" }
}

# PyPI is served through Fastly; FQDN rules need a firewall policy, so this allows HTTPS to the
# published Fastly ranges plus Google APIs (BigQuery, Pub/Sub) via Private Google Access.
resource "google_compute_firewall" "allow_pypi" {
  name               = "radar-stream-allow-pypi"
  network            = google_compute_network.stream.name
  direction          = "EGRESS"
  priority           = 1000
  destination_ranges = ["151.101.0.0/16", "199.232.0.0/16", "199.36.153.8/30"]
  allow {
    protocol = "tcp"
    ports    = ["443"]
  }
}

WITH s AS ({{ snapshot_dates() }}),
r AS (
  SELECT u.snapshot_date, rel.package, rel.version, rel.upload_time, rel.major_version, rel.is_prerelease
  FROM {{ ref('int_universe') }} u
  JOIN s USING (snapshot_date)
  JOIN {{ ref('stg_releases') }} rel ON rel.package = u.package AND {{ as_of('rel.upload_time') }}
),
gaps AS (
  SELECT *, TIMESTAMP_DIFF(upload_time,
           LAG(upload_time) OVER (PARTITION BY snapshot_date, package ORDER BY upload_time), HOUR) / 24.0 AS gap_days
  FROM r
)
SELECT
  snapshot_date, package,
  DATE_DIFF(snapshot_date, DATE(MIN(upload_time)), DAY) AS package_age_days,
  DATE_DIFF(snapshot_date, DATE(MAX(upload_time)), DAY) AS days_since_last_release,
  COUNT(*) AS n_releases,
  COUNTIF(upload_time >= TIMESTAMP({{ window_start(12, 'snapshot_date') }})) AS releases_12m,
  APPROX_QUANTILES(gap_days, 2 IGNORE NULLS)[SAFE_OFFSET(1)] AS median_release_gap_days,
  COUNT(DISTINCT major_version) AS n_major_versions,
  MAX(major_version) AS latest_major_version,
  SAFE_DIVIDE(COUNTIF(is_prerelease), COUNT(*)) AS prerelease_share,
  MAX(upload_time) AS max_source_event_time
FROM gaps
GROUP BY snapshot_date, package

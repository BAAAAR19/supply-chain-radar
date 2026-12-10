WITH s AS ({{ snapshot_dates() }}),
a AS (
  SELECT u.snapshot_date, u.package, adv.group_id, adv.first_seen, adv.max_severity
  FROM {{ ref('int_universe') }} u
  JOIN s USING (snapshot_date)
  JOIN {{ ref('stg_advisories') }} adv ON adv.package = u.package AND {{ as_of('adv.first_seen') }}
)
SELECT
  u.snapshot_date, u.package,
  COUNT(a.group_id) AS n_advisories_before,
  COUNTIF(a.first_seen >= TIMESTAMP({{ window_start(12, 'u.snapshot_date') }})) AS advisories_12m,
  DATE_DIFF(u.snapshot_date, DATE(MAX(a.first_seen)), DAY) AS days_since_last_advisory,
  MAX(CASE a.max_severity WHEN 'CRITICAL' THEN 4 WHEN 'HIGH' THEN 3 WHEN 'MODERATE' THEN 2 WHEN 'LOW' THEN 1 ELSE 0 END) AS max_severity_before,
  ARRAY_AGG(a.group_id IGNORE NULLS) AS advisory_group_ids_before,
  MAX(a.first_seen) AS max_source_event_time
FROM {{ ref('int_universe') }} u
LEFT JOIN a USING (snapshot_date, package)
GROUP BY u.snapshot_date, u.package

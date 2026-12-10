{{ config(cluster_by=['package']) }}
-- y = 1 if a non-withdrawn, non-malicious advisory for the package is first seen in
-- (snapshot date, snapshot date + 12 months]. Labels are the only place future data is allowed.
WITH u AS (SELECT snapshot_date, package FROM {{ ref('int_universe') }}),
a AS (
  SELECT u.snapshot_date, u.package, adv.group_id, adv.max_severity
  FROM u JOIN {{ ref('stg_advisories') }} adv
    ON adv.package = u.package
   AND adv.first_seen >= {{ snapshot_end('u.snapshot_date') }}
   AND adv.first_seen < TIMESTAMP(DATE_ADD(DATE_ADD(u.snapshot_date, INTERVAL 12 MONTH), INTERVAL 1 DAY))
)
SELECT
  u.snapshot_date, u.package,
  DATE_ADD(u.snapshot_date, INTERVAL 12 MONTH) AS label_window_end,
  CAST(COUNT(a.group_id) > 0 AS INT64) AS y,
  COUNT(a.group_id) AS n_advisories,
  MAX(CASE a.max_severity WHEN 'CRITICAL' THEN 4 WHEN 'HIGH' THEN 3 WHEN 'MODERATE' THEN 2 WHEN 'LOW' THEN 1 ELSE 0 END) AS max_severity,
  ARRAY_AGG(a.group_id IGNORE NULLS) AS label_group_ids
FROM u LEFT JOIN a USING (snapshot_date, package)
GROUP BY 1, 2

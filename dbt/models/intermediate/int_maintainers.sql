-- Maintainer identity = first non-empty of maintainer_email, author_email, maintainer, author.
WITH s AS ({{ snapshot_dates() }}),
r AS (
  SELECT u.snapshot_date, rel.package, rel.upload_time, rel.maintainer_identity
  FROM {{ ref('int_universe') }} u
  JOIN s USING (snapshot_date)
  JOIN {{ ref('stg_releases') }} rel ON rel.package = u.package AND {{ as_of('rel.upload_time') }}
),
first_seen AS (
  SELECT snapshot_date, package, maintainer_identity, MIN(upload_time) AS first_time
  FROM r WHERE maintainer_identity IS NOT NULL GROUP BY 1, 2, 3
),
latest AS (
  SELECT snapshot_date, package,
         ARRAY_AGG(maintainer_identity IGNORE NULLS ORDER BY upload_time DESC LIMIT 1)[SAFE_OFFSET(0)] AS latest_identity,
         MIN(upload_time) AS first_upload, MAX(upload_time) AS max_source_event_time
  FROM r GROUP BY 1, 2
)
SELECT
  l.snapshot_date, l.package,
  COUNT(DISTINCT f.maintainer_identity) AS n_maintainer_identities,
  COUNT(DISTINCT IF(f.first_time >= TIMESTAMP({{ window_start(12, 'l.snapshot_date') }}), f.maintainer_identity, NULL)) AS new_identities_12m,
  -- The current identity first appeared in the last 12 months, on a package older than that.
  LOGICAL_OR(f.maintainer_identity = l.latest_identity
             AND f.first_time >= TIMESTAMP({{ window_start(12, 'l.snapshot_date') }})
             AND l.first_upload < TIMESTAMP({{ window_start(12, 'l.snapshot_date') }})) AS maintainer_change_12m,
  l.latest_identity IS NULL AS maintainer_unknown,
  l.max_source_event_time
FROM latest l
LEFT JOIN first_seen f USING (snapshot_date, package)
GROUP BY l.snapshot_date, l.package, l.latest_identity, l.max_source_event_time

-- Facts about the latest non-prerelease release as of the snapshot (prereleases if that is all
-- there is). "Current Python" is the newest CPython minor released by the snapshot date.
WITH s AS ({{ snapshot_dates() }}),
cur AS (
  SELECT s.snapshot_date, ARRAY_AGG(p.minor ORDER BY p.release_date DESC LIMIT 1)[OFFSET(0)] AS current_minor
  FROM s JOIN {{ ref('python_releases') }} p ON p.release_date <= s.snapshot_date
  GROUP BY 1
),
latest AS (
  SELECT u.snapshot_date, u.package,
    ARRAY_AGG(STRUCT(rel.upload_time, rel.has_platform_wheel, rel.has_wheel, rel.has_license,
                     rel.py_minors, rel.requires_python, rel.deps, rel.has_requires_dist)
              ORDER BY rel.is_prerelease, rel.upload_time DESC LIMIT 1)[OFFSET(0)] AS l
  FROM {{ ref('int_universe') }} u
  JOIN s USING (snapshot_date)
  JOIN {{ ref('stg_releases') }} rel ON rel.package = u.package AND {{ as_of('rel.upload_time') }}
  GROUP BY 1, 2
)
SELECT
  latest.snapshot_date, latest.package,
  l.has_platform_wheel, l.has_wheel, l.has_license,
  ARRAY_LENGTH(l.py_minors) > 0 AS declares_python_versions,
  cur.current_minor IN UNNEST(l.py_minors) AS supports_current_python,
  l.requires_python IS NOT NULL AND TRIM(l.requires_python) != '' AS has_requires_python,
  l.upload_time AS max_source_event_time
FROM latest
JOIN cur USING (snapshot_date)

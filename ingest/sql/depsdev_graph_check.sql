-- deps.dev's own parse of direct requirements for the latest release of each PyPI package at
-- the snapshot nearest the check date. Used only to validate our graph built from requires_dist.
-- PyPIRequirements is only published from 2026 onward, so the check runs on a 2026 snapshot.
WITH versions AS (
  SELECT Name, Version, VersionInfo.Ordinal AS ord
  FROM `bigquery-public-data.deps_dev_v1.PackageVersions`
  WHERE DATE(SnapshotAt) = DATE(@depsdev_snapshot) AND System = 'PYPI' AND VersionInfo.IsRelease
),
latest AS (
  SELECT Name, ARRAY_AGG(Version ORDER BY ord DESC LIMIT 1)[OFFSET(0)] AS Version
  FROM versions GROUP BY Name
)
SELECT DISTINCT
  LOWER(REGEXP_REPLACE(r.Name, r'[-_.]+', '-')) AS package,
  LOWER(REGEXP_REPLACE(d.ProjectName, r'[-_.]+', '-')) AS dependency
FROM `bigquery-public-data.deps_dev_v1.PyPIRequirements` r
JOIN latest l USING (Name, Version), UNNEST(r.Dependencies) d
WHERE DATE(r.SnapshotAt) = DATE(@depsdev_snapshot)
  AND (d.EnvironmentMarker IS NULL OR NOT REGEXP_CONTAINS(d.EnvironmentMarker, r'extra\s*=='))

-- Candidate repository URLs per package from PyPI metadata (owned table) and deps.dev.
-- Scored and deduplicated in Python (ingest/repo_map.py).
WITH latest AS (
  SELECT package, ARRAY_AGG(meta ORDER BY upload_time DESC LIMIT 1)[OFFSET(0)] AS meta
  FROM `{project}.{raw}.pypi_releases`
  GROUP BY package
)
SELECT package, 'pypi_home_page' AS source, meta.home_page AS label_url FROM latest
WHERE meta.home_page IS NOT NULL
UNION ALL
SELECT package, 'pypi_project_url' AS source, u AS label_url FROM latest, UNNEST(meta.project_urls) u
UNION ALL
SELECT DISTINCT LOWER(REGEXP_REPLACE(Name, r'[-_.]+', '-')) AS package,
  CONCAT('depsdev_', LOWER(RelationProvenance)) AS source,
  CONCAT('https://github.com/', ProjectName) AS label_url
FROM `bigquery-public-data.deps_dev_v1.PackageVersionToProject`
WHERE DATE(SnapshotAt) = DATE(@depsdev_snapshot) AND System = 'PYPI' AND ProjectType = 'GITHUB'

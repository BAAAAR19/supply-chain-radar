{{ config(materialized='table', cluster_by=['package'],
          partition_by={'field': 'upload_time', 'data_type': 'timestamp', 'granularity': 'month'}) }}
-- Slim, parsed copy of raw.pypi_releases so downstream models never rescan the 10 GB raw table.
SELECT
  package,
  version,
  upload_time,
  meta.requires_python AS requires_python,
  LOWER(TRIM(COALESCE(
    NULLIF(TRIM(meta.maintainer_email), ''), NULLIF(TRIM(meta.author_email), ''),
    NULLIF(TRIM(meta.maintainer), ''), NULLIF(TRIM(meta.author), '')
  ))) AS maintainer_identity,
  (
    (meta.license IS NOT NULL AND LOWER(TRIM(meta.license)) NOT IN ('', 'unknown', 'none', 'unlicensed'))
    OR IFNULL(TRIM(meta.license_expression), '') != ''
    OR EXISTS (SELECT 1 FROM UNNEST(meta.classifiers) c WHERE STARTS_WITH(c, 'License ::'))
  ) AS has_license,
  ARRAY(
    SELECT DISTINCT REGEXP_EXTRACT(c, r'Python :: (3\.\d+)$')
    FROM UNNEST(meta.classifiers) c WHERE REGEXP_CONTAINS(c, r'Python :: 3\.\d+$')
  ) AS py_minors,
  -- Dependency names only: version constraints are ignored and extra-only requirements dropped
  -- (v1 limitation, see DECISIONS.md).
  ARRAY(
    SELECT DISTINCT LOWER(REGEXP_REPLACE(REGEXP_EXTRACT(r, r'^\s*([A-Za-z0-9][A-Za-z0-9._-]*)'), r'[-_.]+', '-'))
    FROM UNNEST(meta.requires_dist) r
    WHERE NOT REGEXP_CONTAINS(r, r'extra\s*==')
      AND REGEXP_EXTRACT(r, r'^\s*([A-Za-z0-9][A-Za-z0-9._-]*)') IS NOT NULL
  ) AS deps,
  IFNULL(ARRAY_LENGTH(meta.requires_dist), 0) > 0 AS has_requires_dist,
  has_wheel,
  has_sdist,
  has_platform_wheel,
  SAFE_CAST(REGEXP_EXTRACT(version, r'^[vV]?(\d+)') AS INT64) AS major_version,
  REGEXP_CONTAINS(LOWER(version), r'(\d)(a|b|rc|c|alpha|beta|pre|preview|dev)\d*') AS is_prerelease
FROM {{ source('raw', 'pypi_releases') }}

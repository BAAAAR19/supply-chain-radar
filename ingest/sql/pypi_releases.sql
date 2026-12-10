-- One row per release (package, version). Release-level rather than file-level to keep owned
-- storage small; file-level facts are folded into flags (see DECISIONS.md 2026-12-10).
-- Metadata comes from the richest file of the release: wheels first, because old sdists often
-- have no requires_dist.
WITH files AS (
  SELECT
    LOWER(REGEXP_REPLACE(name, r'[-_.]+', '-')) AS package,
    name AS raw_name,
    version,
    upload_time,
    packagetype,
    filename,
    STRUCT(
      requires_dist, requires_python, author, author_email, maintainer, maintainer_email,
      license, license_expression,
      ARRAY(SELECT c FROM UNNEST(classifiers) c
            WHERE STARTS_WITH(c, 'Programming Language :: Python ::') OR STARTS_WITH(c, 'License ::')) AS classifiers,
      home_page, project_urls
    ) AS meta,
    ARRAY_LENGTH(requires_dist) AS n_req
  FROM `bigquery-public-data.pypi.distribution_metadata`
)
SELECT
  package,
  version,
  MIN(upload_time) AS upload_time,
  ANY_VALUE(raw_name) AS raw_name,
  COUNT(*) AS n_files,
  LOGICAL_OR(packagetype = 'bdist_wheel') AS has_wheel,
  LOGICAL_OR(packagetype = 'sdist') AS has_sdist,
  LOGICAL_OR(packagetype = 'bdist_wheel' AND NOT ENDS_WITH(filename, '-none-any.whl')) AS has_platform_wheel,
  ARRAY_AGG(meta ORDER BY packagetype = 'bdist_wheel' DESC, IFNULL(n_req, -1) DESC, upload_time LIMIT 1)[OFFSET(0)] AS meta
FROM files
GROUP BY package, version

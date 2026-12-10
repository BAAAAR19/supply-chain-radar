-- One numeric GitHub repo id per package, where the mapped repo was seen in GH Archive.
WITH ids AS (
  SELECT repo_name, ARRAY_AGG(repo_id ORDER BY seen_month DESC, repo_id DESC LIMIT 1)[OFFSET(0)] AS repo_id
  FROM {{ source('raw', 'gh_repo_ids') }}
  GROUP BY repo_name
)
SELECT m.package, m.repo, m.confidence AS repo_confidence, ids.repo_id
FROM {{ source('raw', 'pkg_repo_map') }} m
LEFT JOIN ids ON ids.repo_name = m.repo

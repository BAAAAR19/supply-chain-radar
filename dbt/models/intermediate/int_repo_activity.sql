-- GitHub activity in the 12 months before the snapshot. Every window is 12 months for every
-- snapshot, because GH Archive history in raw starts in 2019-01. A package without an active,
-- mapped repo gets NULLs (never zeros: zeros would read as abandonment).
WITH s AS ({{ snapshot_dates() }}),
pkg AS (
  SELECT u.snapshot_date, u.package, p.repo_id, p.repo_confidence
  FROM {{ ref('int_universe') }} u
  LEFT JOIN {{ ref('stg_package_repo') }} p USING (package)
),
ev AS (
  SELECT pkg.snapshot_date, pkg.package, a.actor_id, a.period_end, a.pushes, a.pr_events, a.issue_events, a.events
  FROM pkg
  JOIN s USING (snapshot_date)
  JOIN {{ ref('stg_gh_actor') }} a
    ON a.repo_id = pkg.repo_id
   AND {{ as_of('a.period_end', kind='date') }}
   AND a.month > {{ window_start(12) }}
),
per_actor AS (
  SELECT snapshot_date, package, actor_id, SUM(pushes) AS pushes FROM ev GROUP BY 1, 2, 3
),
top AS (
  SELECT snapshot_date, package, SAFE_DIVIDE(MAX(pushes), NULLIF(SUM(pushes), 0)) AS top_contributor_push_share
  FROM per_actor GROUP BY 1, 2
),
agg AS (
  SELECT snapshot_date, package,
    SUM(pushes) AS pushes_12m,
    SUM(pr_events) AS pr_events_12m,
    SUM(issue_events) AS issue_events_12m,
    SUM(events) AS events_12m,
    COUNT(DISTINCT actor_id) AS contributors_12m,
    COUNT(DISTINCT IF(pushes > 0, actor_id, NULL)) AS pushers_12m,
    DATE_DIFF(snapshot_date, MAX(IF(pushes > 0, period_end, NULL)), MONTH) AS months_since_last_push,
    MAX(TIMESTAMP(period_end)) AS max_period_end
  FROM ev GROUP BY 1, 2
)
SELECT
  pkg.snapshot_date, pkg.package,
  pkg.repo_id IS NOT NULL AND agg.events_12m > 0 AS has_repo,
  pkg.repo_id IS NOT NULL AS repo_mapped,
  pkg.repo_confidence,
  agg.pushes_12m, agg.pr_events_12m, agg.issue_events_12m, agg.events_12m,
  agg.contributors_12m, agg.pushers_12m, top.top_contributor_push_share,
  agg.months_since_last_push,
  -- the latest instant any counted event could have happened (end of its month, end of day)
  TIMESTAMP_SUB(TIMESTAMP_ADD(agg.max_period_end, INTERVAL 1 DAY), INTERVAL 1 MICROSECOND) AS max_source_event_time
FROM pkg
LEFT JOIN agg USING (snapshot_date, package)
LEFT JOIN top USING (snapshot_date, package)

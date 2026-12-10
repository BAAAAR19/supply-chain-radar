-- Bytes billed and on-demand cost by pipeline stage, per day (scheduled query -> monitoring.daily_cost).
-- Every job the project runs carries `phase` and `component` labels (common/bq.py, dbt query-comment).
SELECT
  DATE(creation_time) AS day,
  IFNULL((SELECT value FROM UNNEST(labels) WHERE key = 'phase'), 'unlabelled') AS phase,
  IFNULL((SELECT value FROM UNNEST(labels) WHERE key = 'component'), 'unlabelled') AS component,
  COUNT(*) AS jobs,
  ROUND(SUM(total_bytes_billed) / POW(1024, 3), 2) AS gib_billed,
  -- on-demand list price per TiB in the US multi-region; the first 1 TiB each month is free
  ROUND(SUM(total_bytes_billed) / POW(1024, 4) * 6.25, 4) AS list_cost_usd
FROM `region-us`.INFORMATION_SCHEMA.JOBS_BY_PROJECT
WHERE creation_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 90 DAY)
  AND job_type = 'QUERY'
  AND state = 'DONE'
GROUP BY day, phase, component
ORDER BY day DESC, gib_billed DESC

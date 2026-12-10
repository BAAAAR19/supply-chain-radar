WITH s AS ({{ snapshot_dates() }}),
dl AS (
  SELECT s.snapshot_date, d.package, d.sample_day, d.est_downloads
  FROM s JOIN {{ ref('stg_downloads') }} d
    ON {{ as_of('d.sample_day', kind='date') }} AND d.sample_day > {{ window_start(12) }}
),
agg AS (
  SELECT
    snapshot_date, package,
    SUM(IF(sample_day > DATE_SUB(snapshot_date, INTERVAL 3 MONTH), est_downloads, 0)) AS downloads_3m,
    SUM(IF(sample_day > DATE_SUB(snapshot_date, INTERVAL 6 MONTH), est_downloads, 0)) AS downloads_6m,
    SUM(est_downloads) AS downloads_12m,
    SUM(IF(sample_day <= DATE_SUB(snapshot_date, INTERVAL 6 MONTH), est_downloads, 0)) AS downloads_prev_6m,
    MAX(TIMESTAMP(sample_day)) AS max_source_event_time
  FROM dl GROUP BY 1, 2
),
scaled AS (
  SELECT a.snapshot_date, a.package,
    SAFE_DIVIDE(a.downloads_3m * 3, cal.samples_3m) AS downloads_3m,
    SAFE_DIVIDE(a.downloads_6m * 6, cal.samples_6m) AS downloads_6m,
    SAFE_DIVIDE(a.downloads_12m * 12, cal.samples_12m) AS downloads_12m,
    SAFE_DIVIDE(a.downloads_prev_6m * 6, cal.samples_prev_6m) AS downloads_prev_6m,
    cal.samples_12m AS n_samples_12m,
    a.max_source_event_time
  FROM agg a JOIN {{ ref('int_sample_calendar') }} cal USING (snapshot_date)
)
SELECT
  u.snapshot_date, u.package,
  a.downloads_3m, a.downloads_6m, a.downloads_12m, a.n_samples_12m,
  SAFE_DIVIDE(a.downloads_6m + 1, a.downloads_prev_6m + 1) AS growth_6m,
  PERCENT_RANK() OVER (PARTITION BY u.snapshot_date ORDER BY a.downloads_12m) AS popularity_pct,
  a.max_source_event_time
FROM {{ ref('int_universe') }} u
JOIN scaled a USING (snapshot_date, package)

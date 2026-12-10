-- Packages per snapshot: at least one release before the snapshot date and at least
-- var('universe_min_downloads_6m') estimated downloads in the six months before it.
WITH s AS ({{ snapshot_dates() }}),
rel AS (
  SELECT s.snapshot_date, r.package, MIN(r.upload_time) AS first_upload, MAX(r.upload_time) AS last_upload
  FROM s JOIN {{ ref('stg_releases') }} r ON {{ as_of('r.upload_time') }}
  GROUP BY 1, 2
),
dl AS (
  SELECT s.snapshot_date, d.package, SUM(d.est_downloads) AS downloads_6m,
         MAX(TIMESTAMP(d.sample_day)) AS last_sample
  FROM s JOIN {{ ref('stg_downloads') }} d
    ON {{ as_of('d.sample_day', kind='date') }} AND d.sample_day > {{ window_start(6) }}
  GROUP BY 1, 2
)
SELECT
  rel.snapshot_date,
  s.role,
  rel.package,
  dl.downloads_6m * 6 / cal.samples_6m AS downloads_6m,
  GREATEST(rel.last_upload, dl.last_sample) AS max_source_event_time
FROM rel
JOIN dl USING (snapshot_date, package)
JOIN s USING (snapshot_date)
JOIN {{ ref('int_sample_calendar') }} cal USING (snapshot_date)
WHERE cal.samples_6m > 0
  AND dl.downloads_6m * 6 / cal.samples_6m >= {{ var('universe_min_downloads_6m') }}

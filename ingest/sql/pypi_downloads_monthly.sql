-- One sampled day per month (the first Sunday), scaled to a monthly estimate.
-- Only the clustered `project` column is read; the date filter prunes to one partition.
SELECT
  LOWER(REGEXP_REPLACE(project, r'[-_.]+', '-')) AS package,
  DATE(@month_start) AS month,
  DATE(@sample_day) AS sample_day,
  COUNT(*) AS sampled_downloads,
  COUNT(*) * @days_in_month AS est_downloads
FROM `bigquery-public-data.pypi.file_downloads`
WHERE DATE(timestamp) = DATE(@sample_day)
GROUP BY package

-- How many monthly download samples exist in each trailing window, across the whole table.
-- Popularity sums are scaled by (months in window / sampled months), so features mean the same
-- with a full monthly series (training) and with sparser sampling (live scoring). A package that
-- is missing from a sampled month had zero downloads that day: that is why the count is global,
-- never per package.
WITH s AS ({{ snapshot_dates() }}),
months AS (SELECT DISTINCT month, sample_day FROM {{ ref('stg_downloads') }})
SELECT
  s.snapshot_date,
  COUNTIF(m.sample_day > DATE_SUB(s.snapshot_date, INTERVAL 3 MONTH)) AS samples_3m,
  COUNTIF(m.sample_day > DATE_SUB(s.snapshot_date, INTERVAL 6 MONTH)) AS samples_6m,
  COUNTIF(m.sample_day > DATE_SUB(s.snapshot_date, INTERVAL 12 MONTH)) AS samples_12m,
  COUNTIF(m.sample_day <= DATE_SUB(s.snapshot_date, INTERVAL 6 MONTH)) AS samples_prev_6m
FROM s
JOIN months m ON {{ as_of('m.sample_day', kind='date') }} AND m.sample_day > {{ window_start(12) }}
GROUP BY s.snapshot_date

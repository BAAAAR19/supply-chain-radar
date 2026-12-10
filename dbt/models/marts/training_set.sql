{{ config(cluster_by=['package'], partition_by={'field': 'snapshot_date', 'data_type': 'date', 'granularity': 'month'}) }}
-- Features joined to labels. A row is only usable for training once its label window has
-- closed; label_complete says whether it has, as of the last date data is trusted (mid-2025).
SELECT f.* EXCEPT (max_source_event_time), l.y, l.n_advisories, l.max_severity, l.label_window_end,
       l.label_window_end <= DATE '2025-06-30' AS label_complete
FROM {{ ref('features_snapshot') }} f
JOIN {{ ref('labels') }} l USING (snapshot_date, package)

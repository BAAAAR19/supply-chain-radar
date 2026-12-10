-- period_end is the latest moment an event in this month could have happened. Comparing it
-- (not `month`) with the snapshot keeps a partial month out of every feature.
SELECT repo_id, actor_id, month, LAST_DAY(month) AS period_end,
       pushes, pr_events, issue_events, release_events, events
FROM {{ source('raw', 'gh_actor_monthly') }}

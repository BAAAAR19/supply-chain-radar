-- Repo x month activity, derived from the owned actor-level table (no public scan).
SELECT
  repo_id,
  month,
  SUM(pushes) AS pushes,
  SUM(pr_events) AS pr_events,
  SUM(issue_events) AS issue_events,
  SUM(release_events) AS release_events,
  SUM(events) AS events,
  COUNT(DISTINCT actor_id) AS actors,
  SAFE_DIVIDE(MAX(pushes), NULLIF(SUM(pushes), 0)) AS top_actor_push_share
FROM `{project}.{raw}.gh_actor_monthly`
WHERE month = DATE(@month_start)
GROUP BY repo_id, month

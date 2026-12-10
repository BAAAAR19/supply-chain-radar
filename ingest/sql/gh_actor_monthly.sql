-- Repo x actor x month event counts for mapped repos only. The payload column is never read,
-- so "pull requests opened" is approximated by all PullRequestEvents (see DECISIONS.md).
SELECT
  repo.id AS repo_id,
  actor.id AS actor_id,
  DATE(@month_start) AS month,
  COUNTIF(type = 'PushEvent') AS pushes,
  COUNTIF(type = 'PullRequestEvent') AS pr_events,
  COUNTIF(type = 'IssuesEvent') AS issue_events,
  COUNTIF(type = 'ReleaseEvent') AS release_events,
  COUNT(*) AS events
FROM `githubarchive.month.{suffix}`
WHERE repo.id IN (SELECT repo_id FROM `{project}.{raw}.gh_repo_ids`)
  AND actor.id NOT IN (SELECT actor_id FROM `{project}.{raw}.gh_bot_actors`)
GROUP BY repo_id, actor_id

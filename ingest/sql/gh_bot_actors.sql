-- Numeric ids of bot accounts, so later scans can drop them without reading actor.login.
SELECT DISTINCT actor.id AS actor_id, LOWER(actor.login) AS login
FROM `githubarchive.month.{suffix}`
WHERE ENDS_WITH(LOWER(actor.login), '[bot]') OR ENDS_WITH(LOWER(actor.login), '-bot')

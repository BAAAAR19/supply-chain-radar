-- Resolve mapped repository names to GitHub's stable numeric repo ids. Ids survive renames,
-- and filtering the monthly scans on an integer column is ~40% cheaper than on names.
SELECT DISTINCT repo.id AS repo_id, LOWER(repo.name) AS repo_name, '{suffix}' AS seen_month
FROM `githubarchive.month.{suffix}`
WHERE LOWER(repo.name) IN (SELECT repo FROM `{project}.{raw}.pkg_repo_map`)

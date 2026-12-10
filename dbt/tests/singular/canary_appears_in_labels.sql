{{ config(enabled=var('canary')) }}
-- The planted advisory (one day after the canary snapshot) must make y = 1 for that package.
WITH expected AS (
  SELECT DATE('{{ var("canary_snapshot") }}') AS snapshot_date, '{{ var("canary_package") }}' AS package
)
SELECT e.*
FROM expected e
LEFT JOIN {{ ref('labels') }} l USING (snapshot_date, package)
WHERE l.package IS NULL OR l.y != 1 OR 'CANARY' NOT IN UNNEST(l.label_group_ids)

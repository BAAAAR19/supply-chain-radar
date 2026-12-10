{{ config(enabled=var('canary')) }}
-- ...and must not reach any feature for the canary snapshot or any earlier one.
SELECT snapshot_date, package
FROM {{ ref('int_history') }}
WHERE 'CANARY' IN UNNEST(advisory_group_ids_before)
  AND snapshot_date <= DATE('{{ var("canary_snapshot") }}')

SELECT group_id, package, first_seen, max_severity
FROM {{ source('raw', 'osv_pypi') }}
{% if var('canary') %}
UNION ALL
-- Canary: a fake advisory one day after a snapshot. It must show up in labels and nowhere else.
SELECT 'CANARY' AS group_id, '{{ var("canary_package") }}' AS package,
       TIMESTAMP(DATE_ADD(DATE('{{ var("canary_snapshot") }}'), INTERVAL 1 DAY)) AS first_seen,
       'CRITICAL' AS max_severity
{% endif %}

{# The snapshot dates to build: the seed for training, or one live date for scoring. #}
{% macro snapshot_dates() -%}
  {%- if var('live_snapshot_date') -%}
    SELECT DATE('{{ var("live_snapshot_date") }}') AS snapshot_date, 'live' AS role
  {%- else -%}
    SELECT snapshot_date, role FROM {{ ref('snapshots') }}
  {%- endif -%}
{%- endmacro %}

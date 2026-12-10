{#
  The one rule every feature obeys: only data that existed by the end of the snapshot day.
  `column` may be a DATE or a TIMESTAMP; snapshot_date is a DATE. Every intermediate model
  filters through this macro, and the no_future_events test checks the result.
#}
{% macro as_of(column, snapshot_col='s.snapshot_date', kind='timestamp') -%}
  {%- if kind == 'date' -%}
    {{ column }} <= {{ snapshot_col }}
  {%- else -%}
    {{ column }} < TIMESTAMP(DATE_ADD({{ snapshot_col }}, INTERVAL 1 DAY))
  {%- endif -%}
{%- endmacro %}

{# Start of a trailing window that ends on the snapshot date, e.g. the last 12 months. #}
{% macro window_start(months, snapshot_col='s.snapshot_date') -%}
  DATE_SUB({{ snapshot_col }}, INTERVAL {{ months }} MONTH)
{%- endmacro %}

{# End of a snapshot day as a timestamp, for comparing against event times. #}
{% macro snapshot_end(snapshot_col='s.snapshot_date') -%}
  TIMESTAMP(DATE_ADD({{ snapshot_col }}, INTERVAL 1 DAY))
{%- endmacro %}

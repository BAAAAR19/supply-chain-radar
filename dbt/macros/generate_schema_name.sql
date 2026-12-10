{#
  prod   -> staging / intermediate / marts
  live   -> shares prod staging; writes live_intermediate / live_marts (scoring "today")
  other  -> prefixed with the target dataset, e.g. ci_marts
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
  {%- if custom_schema_name is none -%}{{ target.dataset }}
  {%- elif target.name == 'prod' -%}{{ custom_schema_name | trim }}
  {%- elif target.name == 'live' and custom_schema_name | trim == 'staging' -%}staging
  {%- else -%}{{ target.dataset }}_{{ custom_schema_name | trim }}
  {%- endif -%}
{%- endmacro %}

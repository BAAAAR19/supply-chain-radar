{# prod writes to staging/intermediate/marts; any other target prefixes the dataset (ci_marts). #}
{% macro generate_schema_name(custom_schema_name, node) -%}
  {%- if custom_schema_name is none -%}{{ target.dataset }}
  {%- elif target.name == 'prod' -%}{{ custom_schema_name | trim }}
  {%- else -%}{{ target.dataset }}_{{ custom_schema_name | trim }}
  {%- endif -%}
{%- endmacro %}

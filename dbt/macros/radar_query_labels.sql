{% macro radar_query_labels() %}
  {%- set labels = {"phase": "p2", "component": (node.name if node is defined and node else "dbt")} -%}
  {{ return(tojson(labels)) }}
{% endmacro %}

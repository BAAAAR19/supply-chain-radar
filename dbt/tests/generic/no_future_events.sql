{# Fails on any row whose features read an event after the end of its snapshot day. #}
{% test no_future_events(model, column_name='max_source_event_time') %}
SELECT snapshot_date, package, {{ column_name }}
FROM {{ model }}
WHERE {{ column_name }} >= TIMESTAMP(DATE_ADD(snapshot_date, INTERVAL 1 DAY))
{% endtest %}

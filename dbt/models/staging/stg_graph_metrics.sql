SELECT snapshot_date, package, direct_dependents, transitive_dependents, transitive_exact,
       pagerank, n_dependencies, depth, max_source_event_time
FROM {{ source('graph', 'node_metrics') }}

-- Graph metrics were computed in graph/builder.py from releases uploaded by each snapshot date.
SELECT u.snapshot_date, u.package,
  g.direct_dependents, g.transitive_dependents, g.transitive_exact, g.pagerank, g.n_dependencies, g.depth,
  g.max_source_event_time
FROM {{ ref('int_universe') }} u
LEFT JOIN {{ ref('stg_graph_metrics') }} g USING (snapshot_date, package)

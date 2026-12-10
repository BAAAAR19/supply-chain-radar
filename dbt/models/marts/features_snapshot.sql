{{ config(cluster_by=['package'], partition_by={'field': 'snapshot_date', 'data_type': 'date', 'granularity': 'month'}) }}
-- One row per package per snapshot date. Every column was computed from data that existed on
-- that date (see as_of() and the no_future_events tests on each family).
SELECT
  u.snapshot_date, u.role, u.package,
  -- popularity
  p.downloads_3m, p.downloads_6m, p.downloads_12m, p.growth_6m, p.popularity_pct, p.n_samples_12m,
  -- release behaviour
  r.package_age_days, r.days_since_last_release, r.n_releases, r.releases_12m,
  r.median_release_gap_days, r.n_major_versions, r.latest_major_version, r.prerelease_share,
  -- maintainers
  m.n_maintainer_identities, m.new_identities_12m, m.maintainer_change_12m, m.maintainer_unknown,
  -- repo activity (GH Archive)
  g.has_repo, g.repo_mapped, g.repo_confidence, g.pushes_12m, g.pr_events_12m, g.issue_events_12m,
  g.events_12m, g.contributors_12m, g.pushers_12m, g.top_contributor_push_share, g.months_since_last_push,
  -- dependency graph
  d.direct_dependents, d.transitive_dependents, d.transitive_exact, d.pagerank, d.n_dependencies, d.depth,
  -- history
  h.n_advisories_before, h.advisories_12m, h.days_since_last_advisory, h.max_severity_before,
  -- packaging
  k.has_platform_wheel, k.has_wheel, k.has_license, k.declares_python_versions,
  k.supports_current_python, k.has_requires_python,
  GREATEST(
    u.max_source_event_time,
    IFNULL(p.max_source_event_time, TIMESTAMP '1970-01-01'),
    IFNULL(r.max_source_event_time, TIMESTAMP '1970-01-01'),
    IFNULL(m.max_source_event_time, TIMESTAMP '1970-01-01'),
    IFNULL(g.max_source_event_time, TIMESTAMP '1970-01-01'),
    IFNULL(d.max_source_event_time, TIMESTAMP '1970-01-01'),
    IFNULL(h.max_source_event_time, TIMESTAMP '1970-01-01'),
    IFNULL(k.max_source_event_time, TIMESTAMP '1970-01-01')
  ) AS max_source_event_time
FROM {{ ref('int_universe') }} u
LEFT JOIN {{ ref('int_popularity') }} p USING (snapshot_date, package)
LEFT JOIN {{ ref('int_release_behaviour') }} r USING (snapshot_date, package)
LEFT JOIN {{ ref('int_maintainers') }} m USING (snapshot_date, package)
LEFT JOIN {{ ref('int_repo_activity') }} g USING (snapshot_date, package)
LEFT JOIN {{ ref('int_dependency_graph') }} d USING (snapshot_date, package)
LEFT JOIN {{ ref('int_history') }} h USING (snapshot_date, package)
LEFT JOIN {{ ref('int_packaging') }} k USING (snapshot_date, package)

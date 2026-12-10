# Decisions and data findings

Every data finding and design choice, dated. Newest entries go at the bottom of each section.
Numbers come from `notebooks/00_data_audit.py` and the ingest logs unless stated otherwise.

## Cost guardrails (2026-12-10)

- **Budget:** all BigQuery work in December 2026 stays inside the free 1 TiB/month on-demand
  allowance. `common/bq.py` refuses any query whose dry run is over its per-query cap, or that
  would push month-to-date bytes billed past `RADAR_MONTHLY_BUDGET_GB` (default 950 GB).
  Tested with a deliberately oversized dry run: a 616.5 GB downloads scan was refused against a
  20 GB cap.
- **bq CLI default:** `~/.bigqueryrc` sets `--maximum_bytes_billed=20000000000`. Tested by
  setting it to 1 MB and confirming a 0.6 GB query was rejected by BigQuery.
- **Custom daily quota:** the "Query usage per day" quota is not adjustable on this project
  (free-trial account). The two caps above replace it.
- **Labels:** every job carries `phase` and `component` labels; spend by stage comes from
  `INFORMATION_SCHEMA.JOBS_BY_PROJECT` (see `monitoring/cost_by_label.sql`).
- **Project:** the dedicated project step is pending; everything runs in the project set by
  `RADAR_PROJECT` / `gcloud config`. Moving is a table copy (free) plus `terraform apply`.

## Data audit (Phase 0, 2026-12-10)

### GH Archive
- Mean events per day over one full week in June: 2019 1.62M, 2022 3.11M, 2024 4.66M,
  2025 3.56M, 2026 3.81M.
- Monthly totals are stable at ~107–120M events from 2025-06 to 2026-07, then collapse:
  2026-09 54M, 2026-10 30M, 2026-11 5M, 2026-12 (to date) 1M.
- A level shift of about −30% happens in 2025-06 (149M in May, 108M in June) and the bytes per
  event fall sharply from 2025-10 (payload trimming). Neither affects training: every feature
  window ends by 2024-06-30.
- **Decision:** the plan's mid-2025 cut-off stands. Live scoring always uses the fallback model
  without GitHub features and sets `degraded=true`.

### PyPI release metadata (`distribution_metadata`)
- 196 GB, 27.0M file rows, partitioned by `upload_time` (not clustered).
- Earliest upload 2005-03-21.
- Share of releases with a non-empty `requires_dist`, by year: 2017 31%, 2018 42%, 2019 52%,
  2020 59%, 2021 65%, 2022 68%, 2023 71%, 2024 82%, 2025 89%. Empty can mean "no deps" or
  "metadata missing" (old sdists); they cannot be told apart.
- **Decision:** the graph builder uses the latest release as of the snapshot, falling back to
  the most recent earlier release with `requires_dist` when the latest has none and ships no
  wheel. Recorded as a limitation; early snapshots have a thinner graph.
- No `yanked` column exists in the BigQuery table, so the "yanked releases" feature is dropped.

### PyPI downloads (`file_downloads`)
- 1.52 PB, 3.87T rows; partitioned by day on `timestamp`, clustered by `project`.
- Bytes for one day, `project` column only: 2019-06-15 1.3 GB, 2021 7.2 GB, 2023 16.6 GB,
  2024 18.8 GB, 2025-06-15 33.7 GB, 2026-09-15 98 GB. A Sunday (2023-06-18) is 9.4 GB, about
  57% of a weekday.

### deps.dev
- 239 weekly snapshots, 2022-05-08 to 2026-12-07. Every table is partitioned by `SnapshotAt`;
  `Dependencies`, `PackageVersions` and `PackageVersionToProject` are clustered by `System`,
  so a PyPI-only read of one snapshot is cheap (2.5 GB for `Dependencies`).
- `SnapshotAt` values carry sub-second precision: filter with `DATE(SnapshotAt) = ...`, not an
  exact timestamp (an exact match silently prunes to zero partitions).
- Snapshots used: 2023-06-26 (graph validation), 2025-06-30 (repo mapping).

### OSV PyPI export
- 27,243 entries: 14,453 non-malicious, 12,169 `MAL-` (kept apart for v2).
- Merging ids and aliases with union-find gives 7,262 vulnerability groups and 8,455
  (group, package) rows.
- 6,102 groups have more than one entry; in 54% of them the `published` dates differ by more
  than 30 days (median 54 days). Taking the earliest date across aliases matters.
- First-seen counts by year: 2019 233, 2020 354, 2021 913, 2022 961, 2023 595, 2024 771,
  2025 848, 2026 2,949. The 2026 jump is outside every label window.
- **Decision:** first-seen = earliest of `published` and GHSA's `nvd_published_at` across all
  aliases. Withdrawn entries are dropped.

### Snapshot dates
- Confirmed as planned: train 2019-12-31 to 2022-06-30 every six months (6 snapshots),
  validation 2023-06-30, test 2024-06-30. Labels close by 2025-06-30.

## Ingestion (Phase 1, 2026-12-10)

- **Downloads sampling changed from two days a month (1st and 15th) to one: the first Sunday of
  each month.** Two weekday samples over 2019-01..2024-06 would scan ~0.8 TB on their own and
  break the free-tier budget. A fixed weekday keeps the series consistent (the 15th lands on a
  different weekday every month, and Sundays have ~40% fewer downloads than weekdays).
  Monthly estimate = sampled count × days in month. Cost: 408 GB for 66 months.
- **Release-level, not file-level, `pypi_releases`.** One row per (package, version), with
  file facts folded into `has_wheel`, `has_sdist`, `has_platform_wheel`, `n_files`. Metadata is
  taken from the richest file (wheels first). Keeps owned storage well under 10 GB.
- **GitHub activity keyed on numeric repo ids.** Names are resolved to ids once
  (`gh_repo_ids`, 5 months sampled), then monthly scans filter on `repo.id`. Ids survive renames
  and the scan reads ~40% fewer bytes than filtering on names.
- **Bots removed by id.** `gh_bot_actors` holds ids of `[bot]` / `-bot` logins from two months,
  so the monthly scans never read `actor.login`.
- **"Pull requests opened" is approximated by all `PullRequestEvent`s**, and the same for issues:
  the action lives in the large `payload` column, which is never read.
- **Repo map:** 686,705 packages map to a GitHub repo (deps.dev 2025-06-30 plus PyPI URLs).
  The map is static, so `has_repo` is defined as "mapped and the repo had any GH Archive event
  on or before the snapshot date", which removes most of the look-ahead in a static map.
  141,778 mapped repos resolved to ids.
- **Repo-map coverage check (plan target ≥ 70% of the top 10k).** Top 10k by downloads,
  2024-01..06: 91.9% of the top 1k and 89.3% of ranks 1k–10k map to a repo; 88.9% / 79.5% also
  have a GH Archive repo id. Target met.
- Phase 1 coverage: downloads, GH actor and GH activity tables each hold all 66 months,
  2019-01..2024-06. No ingest step refused or failed.

## Dependency graph (Phase 2, 2026-12-10)

- Built from `requires_dist` of each package's latest release at the snapshot (version
  constraints and extra-only requirements ignored). When the latest release has no
  `requires_dist` and no wheel, the most recent release that has it is used: 0.8–2% of packages.
- Transitive dependents: exact sets up to 2,048, HyperLogLog (p=11, ~2.3% error) above that,
  over the SCC-condensed DAG. ~90 s and < 1 GB RAM per snapshot.

  | snapshot   | nodes     | edges     |
  |------------|-----------|-----------|
  | 2019-12-31 |   196,967 |   219,695 |
  | 2023-06-30 |   547,650 |   981,132 |
  | 2024-06-30 |   645,705 | 1,351,324 |
  | 2026-11-30 | 1,088,330 | 2,985,810 |

- **Validation moved from 2023 to 2026.** deps.dev's `PyPIRequirements` has no snapshots before
  2026 (dry runs over earlier date ranges read 0 bytes), so the 2023 comparison in the plan is
  impossible. The graph for the live date 2026-11-30 was compared with deps.dev's parse at its
  nearest snapshot (2.9 GB): over 116,555 packages with dependents in both, Spearman ρ of direct
  dependents is **0.961** (0.986 on deps.dev's top 10k; Pearson on log counts 0.995).
- The largest disagreements are spam clusters: `discordautochat` and `discorudo` have ~2,790
  dependents in our graph and ~105 in deps.dev. `distribution_metadata` keeps releases that
  PyPI later removed, and deps.dev drops them. This inflates dependent counts for a handful of
  spam targets; the model sees it at every snapshot alike, so it is noted as a limitation rather
  than corrected.

## Features and labels (Phase 2, 2026-12-10)

- `dbt build --target prod`: 17 models and 26 tests pass, ~6 GB scanned for the whole build.
  Every intermediate model and `features_snapshot` passes `no_future_events`
  (`max_source_event_time` < snapshot + 1 day) and is unique on (snapshot_date, package).
- Universe (≥ 1,000 estimated downloads in the 6 months before the snapshot) and labels:

  | snapshot   | role  | universe | positives | rate   |
  |------------|-------|---------:|----------:|-------:|
  | 2019-12-31 | train |  101,586 |       123 | 0.121% |
  | 2020-06-30 | train |  118,827 |       127 | 0.107% |
  | 2020-12-31 | train |  136,097 |       158 | 0.116% |
  | 2021-06-30 | train |  162,486 |       183 | 0.113% |
  | 2021-12-31 | train |  141,967 |       222 | 0.156% |
  | 2022-06-30 | train |  216,126 |       233 | 0.108% |
  | 2023-06-30 | valid |  164,152 |       295 | 0.180% |
  | 2024-06-30 | test  |  202,653 |       263 | 0.130% |

  The universe is not monotone (2021-12 dips, 2022-06 jumps): single-day download samples are
  noisy around the 1,000 threshold, and mirror traffic swings. Kept as is; the model is scored
  within each snapshot, so the threshold only decides who is ranked.
- **Canary.** A fake advisory for `requests` dated 2021-07-01 (canary snapshot 2021-06-30 + 1 day)
  is planted in the CI build on fixture data. It appears in `labels` for 2021-06-30 (y = 1) and is
  absent from every feature at or before 2021-06-30; as a positive control it does reach
  `advisory_group_ids_before` from 2021-12-31 on, so the absence test is not vacuous.
- **Reproducibility.** `marts.training_set` fingerprint (BIT_XOR of FARM_FINGERPRINT over each
  row's JSON) is identical before and after a full rebuild from raw: 1,243,894 rows,
  -5201088492046234391.
- CI fixture: `raw_fixture` / `graph_fixture` hold every package in 1 of 300 hash buckets plus
  `requests` (13.7 GB to build once; a CI build on it costs < 1 GB).

## Live scoring inputs (Phase 4, 2026-12-10)

- Live date **2026-11-30**. Only two download samples are taken for it, the first Sundays of
  2026-05 and 2026-11 (147 GB together; a 2026 day scans 73–99 GB). `int_sample_calendar`
  scales every window by the samples it actually holds, so 3/6/12-month totals stay comparable
  with training; with one sample in each half-year, growth_6m is still defined. The cost is
  noise: a single Sunday stands in for six months.
- GH Archive is incomplete from 2026-09 (monthly events fall from ~110M to 54M, 30M and 5M), so
  live scores always come from the fallback model without GH features and are marked
  `degraded = true`. No GH feature is zero-filled.

## Modelling (Phase 3, 2026-12-10)

- **Tuning** on three forward-chaining folds inside the training snapshots (train on all earlier
  snapshots whose labels closed, evaluate on the next). Eight configurations; the smallest trees
  won (15 leaves, ≥ 400 rows per leaf, 300 rounds: mean fold PR-AUC 0.156, against 0.136–0.142
  for 63 leaves). With ~1,000 positives in total, bigger trees memorise.
- **Calibration** is isotonic regression on the within-snapshot percentile of the score, fitted
  on validation. Validation Brier is therefore in-sample; the test Brier is the honest figure.
- **Ablations are small** (validation PR-AUC drop: popularity 0.003, graph 0.005, GH Archive
  0.013). Feature families overlap: release cadence and contributor counts carry much of what
  downloads say. The GH-free fallback model loses 0.013 PR-AUC, which is the price of degraded
  live scoring.
- **Within-decile results are noisy.** Nine of the ten popularity deciles hold 1–37 positives,
  so their PR-AUCs swing on a handful of packages. They are reported as they are; the top decile
  (208 positives) is the one with weight: model 0.352, popularity 0.069, past advisories 0.269.
- **Test run (once, 2026-12-10):** LightGBM PR-AUC 0.334 / P@100 0.61 against past advisories
  0.281 / 0.51 and popularity 0.040 / 0.14. Out-of-sample calibration over-predicts at the top
  (riskiest tenth: 1.55% predicted, 1.12% observed) as the base rate fell from 0.18% to 0.13%.
  The validation run reproduced bit-for-bit inside the final run (seeded, deterministic).

## Live scoring and API (Phase 4, 2026-12-10)

- `serving.score --date 2026-11-30` ran twice; both wrote the same single partition of
  `serving.package_risk` (434,727 packages, unique) and the Parquet copy in GCS. All rows are
  `degraded` (fallback model). The full live pipeline costs ~5 GB of BigQuery per run.
- **Live universe is 2.6× validation's** (434,727 vs 164,152) because 2026 download counts are
  inflated by mirrors and CI, so more packages pass the 1,000-download bar. Ranking within that
  larger universe pushed every percentile up (66 of NetBox's 88 packages showed as top 1%).
  Live percentiles are now taken against the 164,152 most-downloaded live packages, the size
  the calibrator was fitted on. Check: the share of the most-downloaded 1% that lands in the
  top risk 1% is 37.6% on validation and 32.2% live, so live tiers mean what validation tiers meant.
- **Probability cap 0.321.** Isotonic steps above the 99.9th percentile rest on one or two
  validation packages (the top step is 1.0), so probabilities are capped at the calibrator's value
  at the 99.9th percentile. Chosen from validation alone, not from the test result.
- **deps.dev lags new releases.** For recent versions (`Django==6.1.4`, `PyYAML==6.0.4`) deps.dev
  knows the release but has no resolved graph. The resolver then builds the tree from
  `:requirements` (declared requirements, extras skipped, each dependency at its default version)
  and says so in the response. NetBox's requirements: 45 direct → 94 packages, 11 trees built
  this way, 0.58 s cold / 0.02 s warm locally (plan target: < 3 s warm for 50 dependencies).
- The page and API were checked locally in a browser. Cloud Run deployment and making the page
  public are left to the owner (`terraform apply`; the `allUsers` invoker binding in
  `infra/run.tf` is the switch).

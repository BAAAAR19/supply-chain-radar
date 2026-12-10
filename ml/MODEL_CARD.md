# Model card: 12-month advisory risk for PyPI packages (v1)

## What it predicts

For a PyPI package on a given date, the probability that at least one new security advisory
(OSV, PyPI ecosystem, excluding malicious-package `MAL-` entries and withdrawn entries) first
appears for it in the next twelve months. Aliases of the same vulnerability count once, dated by
the earliest of their published dates.

## Intended use

Ranking the packages in a dependency tree so a person can decide where to look first. The score
is a prioritisation aid. It is not a vulnerability scanner, says nothing about known
vulnerabilities in a pinned version, and does not detect malicious packages.

## Data

- **Universe:** packages with at least 1,000 estimated downloads in the six months before the
  snapshot (100,000–216,000 per snapshot).
- **Snapshots:** training 2019-12-31 to 2022-06-30 every six months (6 snapshots, 877,089 rows,
  1,046 positives); validation 2023-06-30 (164,152 rows, 295 positives); test 2024-06-30
  (202,653 rows, 263 positives), scored once.
- **Sources:** PyPI `distribution_metadata` and `file_downloads` (one Sunday sampled per month),
  GH Archive (pushes, pull-request and issue events, contributors; bots removed), the dependency
  graph built from `requires_dist`, OSV. Every feature uses only data available on the snapshot
  date; dbt tests and a canary advisory enforce this in CI.

## Features (41; the fallback model uses the 32 without GH Archive)

| family | features |
|---|---|
| popularity | downloads 3/6/12 months, 6-month growth, popularity percentile |
| releases | age, days since last release, release counts, median gap, major versions, pre-release share |
| maintainers | maintainer identities, new identities and changes in 12 months |
| GH Archive | has repo, pushes, PR and issue events, contributors, pushers, top-contributor share, months since last push |
| graph | direct and transitive dependents, PageRank, dependencies, depth |
| history | advisories before the snapshot, in the last 12 months, days since the last, max severity |
| packaging | wheels, platform wheels, licence, Python version declarations |

The package-to-repo link itself and its confidence are excluded: the map is built from 2025
metadata and would leak.

## Model

LightGBM (15 leaves, ≥ 400 rows per leaf, 300 rounds, learning rate 0.03, row and feature
bagging 0.8, L2 1.0, seeded and
deterministic), tuned on three forward-chaining folds inside the training snapshots. The final
model is trained on training and validation snapshots. Scores are converted to a percentile within
the snapshot, then to a probability by isotonic regression fitted on validation.

## Results

### Validation (2023-06-30, labels to 2024-06-30)

| model | PR-AUC | P@100 | P@1000 | R@1000 |
|---|---:|---:|---:|---:|
| B1 popularity (downloads 12m) | 0.051 | 0.16 | 0.067 | 0.227 |
| B2 logistic (log downloads + age) | 0.052 | 0.18 | 0.065 | 0.220 |
| B3 past advisories | 0.198 | 0.46 | 0.142 | 0.481 |
| **LightGBM (all features)** | **0.269** | **0.57** | **0.162** | **0.549** |
| LightGBM fallback (no GH Archive) | 0.256 | 0.51 | 0.154 | 0.522 |

Base rate 0.18%. Brier 0.00145 (in-sample for the calibrator).

### Test (2024-06-30, labels to 2025-06-30), run once

Final model trained on training and validation snapshots.

| model | PR-AUC | P@100 | P@1000 | R@1000 |
|---|---:|---:|---:|---:|
| B1 popularity (downloads 12m) | 0.040 | 0.14 | 0.054 | 0.205 |
| B2 logistic (log downloads + age) | 0.040 | 0.14 | 0.052 | 0.198 |
| B3 past advisories | 0.281 | 0.51 | 0.144 | 0.548 |
| **LightGBM (all features)** | **0.334** | **0.61** | **0.154** | **0.586** |
| LightGBM fallback (no GH Archive) | 0.319 | 0.59 | 0.147 | 0.559 |

Base rate 0.13%. Brier 0.00103 (out of sample). Calibration holds in the lower bins but
over-predicts at the top: the riskiest tenth was predicted at 1.55% and observed at 1.12%, because
the base rate fell from 0.18% (validation) to 0.13%. Treat probabilities as relative; the ranking
is the reliable output. Top popularity decile (187 of 263 positives): model 0.400, downloads
0.054, past advisories 0.346.

### Ablations (validation PR-AUC drop when a family is removed)

| without | PR-AUC | drop |
|---|---:|---:|
| popularity | 0.265 | 0.003 |
| graph | 0.264 | 0.005 |
| GH Archive | 0.256 | 0.013 |

### Within popularity deciles (validation)

Most deciles hold 1–37 positives, so their PR-AUCs are noisy. In the top decile (208 positives)
the model reaches 0.352 against 0.069 for downloads alone and 0.269 for past advisories. Full
table: `results/validation.json`.

### Most important features (mean |SHAP|, validation)

Median release gap, downloads (12/6/3 months), days since the last release, contributors in the
last 12 months, package age, number of releases, top-contributor push share.

## Live scoring

Monthly, for the snapshot date "today". When any of the twelve months before it has less than half
the usual GH Archive volume or is not ingested, every package is scored with the fallback model and
flagged `degraded`; missing activity is never filled with zeros. For 2026-11-30 this is the case
(GH Archive volume collapses from September 2026). Live popularity features use two sampled days
(2026-05-03 and 2026-11-01), scaled to the same units as training. The live universe is 2.6× larger than
validation's (2026 download counts are inflated), so live percentiles are taken against the
164,152 most-downloaded live packages, the universe size the calibrator was fitted on.
Probabilities are capped at 0.321, the calibrator's value at the 99.9th percentile, because the
steps above it rest on one or two validation packages.

## Known blind spots

- **Deliberate attacks:** account takeovers and malicious uploads are not advisories in this
  sense; see `stream/MODEL_CARD.md` for the separate new-release scorer.
- **Packages with no repo** (about 60% of the universe) have no GitHub features; the model learns
  from their absence, which may stand for different things in different years.
- **Unseen ecosystems:** PyPI only.
- **Label bias:** advisories reflect scrutiny as well as risk; heavily used packages are examined
  more, so the model partly predicts attention.
- **Deleted packages** remain in the dependency graph, inflating dependents for a few spam targets.
- **Small positive counts:** about 1,000 training positives; individual scores for rare kinds of
  packages rest on very little evidence.

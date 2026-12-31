# Open-source supply-chain risk radar

**Paste a `requirements.txt` and see which packages in your dependency tree are most likely to get
a security advisory in the next 12 months, and why.**

![Risk report for a small FastAPI project: 20 packages in the full tree, ranked by risk tier, with the reasons for the top two](docs/images/risk-report.png)

<sub>The page running locally, with scores for the 2026-11-30 snapshot. Probabilities are capped at 32.1%, so the
riskiest packages tie; read the tier first.</sub>

- **It beats the obvious baselines.** On a held-out year, 61 of its 100 highest-ranked packages got
  an advisory, against 51 when ranking by past advisories and 14 when ranking by downloads.
- **It is built not to see the future.** Features are cut off at each snapshot date, dbt tests fail
  the build on any later event, and a planted "canary" advisory dated one day after a snapshot was
  confirmed to reach the label but none of the features.
- **It runs on public data at low cost.** The sources include a 1.5 PB downloads table; sampling and
  byte caps kept all of the BigQuery work to about 0.86 TB, inside the free monthly tier.

The model is LightGBM, trained on six-monthly snapshots of PyPI release metadata, downloads, GitHub
activity, the dependency graph and OSV advisory history, with 100k–216k packages per snapshot. There
is no public demo: run it locally (see [Reproduce](#reproduce)) or deploy it to Cloud Run with
Terraform. The full story is in the [write-up](docs/blog_post.md), the
[decisions log](DECISIONS.md) and the [model card](ml/MODEL_CARD.md).

## Results

Every package with at least 1,000 estimated downloads in the six months before the snapshot is
ranked. Positives are rare (0.13–0.18%), so the metrics are PR-AUC and precision/recall at the top
of the list.

| model | validation PR-AUC | validation P@100 | **test PR-AUC** | **test P@100** | test R@1000 |
|---|---:|---:|---:|---:|---:|
| B1 popularity (downloads, 12 months) | 0.051 | 0.16 | 0.040 | 0.14 | 0.205 |
| B2 logistic (log downloads + age) | 0.052 | 0.18 | 0.040 | 0.14 | 0.198 |
| B3 past advisories | 0.198 | 0.46 | 0.281 | 0.51 | 0.548 |
| **LightGBM, 41 features** | **0.269** | **0.57** | **0.334** | **0.61** | **0.586** |
| LightGBM fallback, no GitHub data | 0.256 | 0.51 | 0.319 | 0.59 | 0.559 |

Validation: 2023-06-30 snapshot, 164,152 packages, 295 with an advisory by 2024-06-30.
Test: 2024-06-30 snapshot, 202,653 packages, 263 positives by 2025-06-30, scored once.

- **Popularity alone is a weak baseline; history is the strong one.** The model beats past
  advisories by 0.05–0.07 PR-AUC, and 61 of its top 100 test packages did get an advisory.
- **It knows more than popularity.** Within the most-downloaded tenth of packages (where 187 of
  the 263 test positives sit), PR-AUC is 0.400 against 0.054 for downloads alone. Lower deciles
  hold too few positives (1–33) to say much; all are in `results/`.
- **No single feature family carries it.** Validation PR-AUC drops by 0.003 without popularity
  features, 0.005 without the dependency graph and 0.013 without GitHub activity.
- **Calibration is approximate:** the riskiest tenth was predicted at 1.55% and observed at 1.12%
  on test. Use the ranking, read the probability as relative.

Details: [`ml/MODEL_CARD.md`](ml/MODEL_CARD.md), [`results/validation.json`](results/validation.json),
[`results/test.json`](results/test.json).

## How it works

```mermaid
flowchart LR
  subgraph Public data in BigQuery
    A[PyPI distribution_metadata]
    B[PyPI file_downloads]
    C[GH Archive]
    D[deps.dev]
  end
  E[OSV export in GCS]
  A & B & C & D -->|byte-capped, labelled jobs| R[(raw: owned extracts)]
  E -->|union-find over aliases| R
  R --> S[dbt staging]
  S --> G[graph builder: SCC + HyperLogLog transitive dependents, PageRank]
  G --> I
  S --> I[dbt intermediate: one model per feature family, as_of() filtered]
  I --> F[(marts.features_snapshot)]
  R --> L[(marts.labels: advisories in the next 12 months)]
  F & L --> T[(marts.training_set)]
  T -->|Parquet export| M[LightGBM + isotonic calibration, MLflow]
  M --> SC[monthly scoring job]
  F --> SC
  SC --> P[(serving.package_risk + Parquet in GCS)]
  P --> API[FastAPI on Cloud Run: parse requirements, resolve tree with deps.dev, rank]
  FEED[PyPI updates feed] --> POLL[poller, every minute] --> PS[Pub/Sub] --> ST[stream scorer: ast-only static analysis] --> BQ[(stream.release_scores)]
```

- **Point-in-time by construction.** Every dbt feature model filters its source with the `as_of()`
  macro (the graph builder applies the same cutoff in its own query) and carries
  `max_source_event_time`; a generic test fails the build if any row holds an event on or after the
  snapshot date + 1 day. A canary advisory dated one day after a snapshot must reach the labels and
  must not reach any feature (it does, and it doesn't, with a positive control showing it reaches
  later snapshots).
- **Forward-chaining validation.** Training snapshots 2019-12 to 2022-06 (every six months),
  validation 2023-06-30, test 2024-06-30, run once. A training snapshot is used only if its
  12-month label window closed before the evaluation date.
- **Cost-capped.** Every query the Python code runs is dry-run first and refused above a per-query cap
  or if it would take the month past a budget. dbt models run under their own `maximum_bytes_billed`.
  Jobs carry `phase` / `component` labels, so `monitoring/cost_by_label.sql` can break cost down by
  stage.

| Directory | What is there |
|---|---|
| `common/` | BigQuery client with dry-run, caps, monthly budget and labels; PEP 503 names |
| `ingest/` | Phase 1 extracts from public data, OSV loader, repo mapping, CI fixture |
| `dbt/` | staging → intermediate (feature families) → marts, leakage tests, canary |
| `graph/` | dependency graph metrics per snapshot, validated against deps.dev |
| `ml/` | tuning, baselines, LightGBM, calibration, ablations, SHAP, model card |
| `serving/` | requirements parser, deps.dev resolver, FastAPI app and page, monthly scorer |
| `stream/` | v2 new-release scorer: poller, Pub/Sub push service, Storage Write API sink |
| `monitoring/` | cost by pipeline stage, feature drift (PSI), Cloud Monitoring dashboard |
| `infra/` | Terraform for the whole GCP project, Workload Identity Federation for CI |
| `notebooks/` | Phase 0 data audit |

## Reproduce

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), the gcloud CLI signed in with
Application Default Credentials, and a GCP project with BigQuery enabled.

```bash
uv venv --python 3.12 && uv pip install -e ".[ml,serve,stream,dbt,dev]"
export RADAR_PROJECT=<your-project>   # every query is capped; see common/config.py
```

```bash
python -m ingest.osv                                   # OSV export -> raw.osv_pypi
python -m ingest.run --table pypi_releases             # and the other tables in ingest/run.py
python -m ingest.repo_map
python -m graph.builder --date 2019-12-31 ...          # one per snapshot in dbt/seeds
cd dbt && DBT_PROFILES_DIR=. dbt seed && DBT_PROFILES_DIR=. dbt build --target prod && cd ..
python -m ml.export && python -m ml.train && python -m ml.train --final
python -m ml.publish v1                                # model + feature list to GCS
python -m serving.score --date 2026-11-30
uvicorn serving.app:app --port 8080                    # http://localhost:8080
```

To stand up the cloud side (Cloud Run, Scheduler, Workflows, Pub/Sub, budgets, alerts, CI
identity) copy `infra/example.tfvars`, fill it in and run `terraform apply` in `infra/`. CI
(`.github/workflows/ci.yml`) runs lint, types, tests, `dbt parse` and `terraform validate` on every
push, and the BigQuery leakage build once the repository variables from Terraform's outputs are set.

## Limitations

- **Advisories are a proxy for risk.** A package with no advisory may simply be unexamined.
  Popular packages get more scrutiny, so popularity predicts advisories partly for that reason.
- **Deliberate attacks are out of scope for v1.** Malicious uploads and account takeovers are
  different events from vulnerabilities; the v2 stream scorer targets the first, and is built but
  not deployed.
- **GH Archive is incomplete from September 2026,** so live scores come from the fallback model
  without GitHub features and are flagged `degraded`.
- **Download counts are sampled:** one Sunday a month for training, two days in 2026 for live
  scoring, scaled by days in the month. Mirrors and CI inflate some packages.
- **Static repo map.** Package-to-repo links come from 2025 metadata; using them for 2019 features
  is mitigated (a repo must have had activity before the snapshot) but not eliminated.
- **Deleted packages stay in the graph.** PyPI's metadata table keeps releases PyPI later removed,
  which inflates dependent counts for a few spam targets.
- **Extras and environment markers** are ignored when building the graph and resolving trees;
  the API reports direct references and local paths as rejected rather than guessing.
- **PyPI only.** Other ecosystems need their own metadata and graph sources.

See `DECISIONS.md` for every data finding and design choice, with the numbers behind it, and
`ml/MODEL_CARD.md` / `stream/MODEL_CARD.md` for the two models.

## Licence

The code is under the [MIT licence](LICENSE). The data is not: PyPI, GH Archive, deps.dev and OSV
data stay under their own terms. The files in `tests/fixtures/requirements/` were copied from the
projects listed in [`SOURCES.txt`](tests/fixtures/requirements/SOURCES.txt) and stay under those
projects' licences.

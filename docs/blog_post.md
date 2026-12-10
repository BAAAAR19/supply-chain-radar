# Predicting next year's PyPI advisories without cheating

*Draft, about 1,500 words.*

Every Python project leans on hundreds of packages it never chose directly. When one of them gets
a security advisory, the work lands on whoever depends on it. So a useful question is: of the
packages I depend on, which are most likely to get an advisory in the next twelve months?

I built a model to answer that for every actively downloaded PyPI package, and a small web page
where you paste a `requirements.txt` and get your whole dependency tree ranked by risk, with
reasons. This post is about the two things that decided whether the result means anything: a
feature pipeline that cannot see the future, and an honest comparison with the dumbest baseline
that could possibly work.

## The trap: models that read tomorrow's newspaper

The training data is a series of snapshots. For each date (every six months from December 2019
to June 2022 for training, June 2023 for validation, June 2024 for test), every package in the
universe gets a row of features describing it *as of that date*, and a label: did an advisory
first appear for it in the following twelve months?

"As of that date" is where projects like this usually go wrong, quietly. The public sources are
current tables, not archives. PyPI's metadata table includes every release ever made, so a naive
"number of releases" for a 2020 snapshot counts releases from 2024. Advisory databases get edited:
an alias published in 2023 for a 2021 vulnerability makes the 2021 vulnerability look newer than
it was. A static package-to-repository map built from 2025 metadata knows about repositories that
did not exist in 2019. Each of these leaks a little future into the features, and a model trained
on leaked features looks brilliant in validation and is useless in production.

Three things keep the pipeline honest.

**Every feature family filters through one macro.** The dbt models are split by family
(popularity, release behaviour, maintainers, GitHub activity, dependency graph, advisory history,
packaging). Each one joins its source to the snapshot calendar through a single `as_of()` macro,
which keeps only events strictly before the day after the snapshot. Each model also carries
`max_source_event_time`, the latest event it read for that row, and a generic dbt test fails the
build if any row's value is on or after the cutoff. The test runs on every model, so a new
feature that forgets the filter breaks CI rather than the results.

**A canary advisory proves it.** In CI, the build plants a fake advisory for `requests`, dated one
day after the June 2021 snapshot. Two tests then check that it shows up in that snapshot's label
(y = 1) and appears in no feature at or before that snapshot. A third check, a positive control,
confirms it does reach the "past advisories" feature from the December 2021 snapshot on, so the
absence is not because the feature is simply broken. On this run: present in labels, absent before
the cutoff, present after it.

**Validation chains forward.** Hyperparameters are tuned on folds that always train on earlier
snapshots and evaluate on a later one, and a training snapshot is only used if its twelve-month
label window had closed before the evaluation date. The June 2024 test snapshot was scored exactly
once, behind a marker file that makes a second run deliberate.

The pipeline is also reproducible: a fingerprint of all 1,243,894 training rows is identical after
rebuilding everything from the raw extracts.

## Advisories cluster in a few places

Advisories are rare. Between 0.11% and 0.18% of the universe gets one in a given year: 123 to 295
packages out of 100,000 to 216,000. Accuracy is meaningless at that rate, and so is ROC-AUC, which
rewards correctly ranking the million obviously safe packages. The metrics that match how the
output is used are PR-AUC and precision at the top of the list: if a security team reviews the top
100 packages, how many of them actually get an advisory?

## The baseline that should embarrass the model

The obvious hypothesis is that popularity explains most of this. Popular packages have more code,
more users and, above all, more people looking for bugs. An advisory is partly a measure of
scrutiny. If a model's ranking is mostly "sort by downloads", it has learned something true but
not useful: everyone already knows `requests` matters.

So the model has to beat three baselines, on the same rows:

- **B1:** sort by downloads in the last twelve months.
- **B2:** logistic regression on log downloads and package age.
- **B3:** past advisories (count, then popularity to break ties): packages that had advisories
  tend to have more.

Validation (June 2023 snapshot, 164,152 packages, 295 got advisories by June 2024):

| model | PR-AUC | P@100 | P@1000 | R@1000 |
|---|---:|---:|---:|---:|
| B1 popularity | 0.051 | 0.16 | 0.067 | 0.23 |
| B2 logistic | 0.052 | 0.18 | 0.065 | 0.22 |
| B3 past advisories | 0.198 | 0.46 | 0.142 | 0.48 |
| LightGBM, all features | **0.269** | **0.57** | **0.162** | **0.55** |
| LightGBM without GitHub data | 0.256 | 0.51 | 0.154 | 0.52 |

And the single test run, a year later (June 2024 snapshot, 202,653 packages, 263 positives by
June 2025), trained on everything up to the validation snapshot:

| model | PR-AUC | P@100 | P@1000 | R@1000 |
|---|---:|---:|---:|---:|
| B1 popularity | 0.040 | 0.14 | 0.054 | 0.21 |
| B2 logistic | 0.040 | 0.14 | 0.052 | 0.20 |
| B3 past advisories | 0.281 | 0.51 | 0.144 | 0.55 |
| LightGBM, all features | **0.334** | **0.61** | **0.154** | **0.59** |
| LightGBM without GitHub data | 0.319 | 0.59 | 0.147 | 0.56 |

The ordering held. The history-based models scored higher on test than on validation, and the
past-advisories baseline jumped most (0.198 to 0.281), which suggests more of the 2024–25
advisories went to packages that already had one. The gaps between models are what carry over.

The surprise is how weak popularity is on its own. Sorting by downloads gets 16 of the top 100
right, where a random top 100 would hold fewer than one. That is a big lift over chance, but past
advisories almost triple it (46), and the model adds another quarter on top (57). The baseline the model really has to beat is
not popularity, it is history.

## Does it know more than popularity?

The sharper test splits the universe into ten popularity deciles and asks for PR-AUC within each.
If the model were just sorting by downloads, it would be no better than downloads inside a decile.

In the top decile, where 208 of the 295 validation positives sit, the model scores 0.352 PR-AUC
against 0.069 for downloads and 0.269 for past advisories; on test the same decile gives 0.400,
0.054 and 0.346. In the lower deciles the numbers are dominated by
noise: most hold between one and fifteen positives, so a single package moves the score a lot. I
report them anyway (they are in `results/validation.json`), and the honest summary is that the
evidence for "knows more than popularity" is strong at the top and too thin to call below it.

The ablations agree that no single family carries the model. Removing popularity features costs
only 0.003 PR-AUC; removing the dependency graph costs 0.005; removing GitHub activity costs 0.013.
Release cadence, time since the last release and the number of recent contributors carry a lot of
the signal that downloads would otherwise provide. The top SHAP features are the median gap between
releases, downloads, days since the last release and contributors in the last twelve months:
actively developed, widely used packages get more advisories, and the model learns how those
interact rather than any one of them.

## What it is and is not

This is a model of *which packages will be found to have vulnerabilities*, not of which packages
are dangerous. It cannot see deliberate attacks (a hijacked maintainer account, a malicious new
upload); those are different events, and the repo's second component, a streaming scorer that
statically analyses every new PyPI release, targets the second. It sees PyPI only. Its labels
inherit the biases of the advisory databases, which cover popular packages far better than
obscure ones.

Calibration needs a caveat too. The probabilities come from isotonic regression fitted on the
validation year, when 0.18% of packages got an advisory; in the test year it was 0.13%, and the
riskiest tenth of packages was predicted at 1.55% but observed at 1.12%. The ranking transfers
between years better than the absolute rate does, so the page shows tiers first.

Live scoring adds one more honest compromise. GH Archive, the public record of GitHub activity,
becomes incomplete from September 2026, so current scores come from the fallback model trained
without GitHub features, and each is flagged as degraded on the page. The validation table shows
what that costs: 0.013 PR-AUC. Filling the missing months with zeros would have been easy and
wrong; the model would have read every project as abandoned.

## Cost

Everything ran on BigQuery's free monthly terabyte: about 0.85 TB for the whole build, including a
five-and-a-half-year backfill of sampled download counts. Every query is dry-run first, refused if
it would exceed a per-query cap or push the month past a budget, and labelled by pipeline stage, so
a scheduled query can attribute every byte. The biggest decision was sampling downloads on one
Sunday a month rather than every day, which turned a multi-terabyte scan into 408 GB.

The code, the decisions log with every number behind these choices, and the model cards are in the
repository.

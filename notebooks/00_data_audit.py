# %% [markdown]
# # Phase 0: data audit
#
# What each public source actually contains, before any modelling decision depends on it.
# The BigQuery queries behind these numbers ran once (about 40 GB in total) and their results
# are saved in `audit_outputs/`; this notebook only reads those files, so re-running it is free.
# Open it with Jupytext (`jupytext --to notebook 00_data_audit.py`) or run it as a script:
#
#     python notebooks/00_data_audit.py      # writes notebooks/audit_outputs/*.png
#
# Findings and the decisions they led to are in DECISIONS.md.

# %%
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

OUT = Path(__file__).resolve().parent / "audit_outputs"

# %% [markdown]
# ## GH Archive: is every month complete?
# Monthly event counts. A drop that is not seasonal means missing hours, and activity
# features built on those months would read as "maintainers went quiet".

# %%
gh = pd.read_csv(OUT / "gh_month_counts.csv", dtype={"month": str})
gh["month"] = pd.to_datetime(gh["month"], format="%Y%m")
fig, ax = plt.subplots(figsize=(9, 3.2))
ax.plot(gh["month"], gh["events"] / 1e6, color="#3b6ea5")
ax.set_ylabel("events (millions)")
ax.set_title("GH Archive events per month")
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig(OUT / "gh_month_counts.png", dpi=120)
recent = gh.tail(8).assign(events_m=lambda d: (d["events"] / 1e6).round(1))
print(recent[["month", "events_m", "gb"]].to_string(index=False))
# Finding: 2026-09 onward collapses (54M, 30M, 5M). Live scoring uses the fallback model.

# %% [markdown]
# ## PyPI metadata: how much of it can build a dependency graph?

# %%
rel = pd.read_csv(OUT / "pypi_releases_by_year.csv")
rel = rel[rel["yr"] >= 2012]
fig, ax = plt.subplots(figsize=(9, 3.2))
ax.plot(rel["yr"], rel["share_requires_dist"], label="has requires_dist", color="#3b6ea5")
ax.plot(rel["yr"], rel["share_wheel"], label="is a wheel", color="#c0504d")
ax.set_ylim(0, 1)
ax.set_title("Share of releases by upload year")
ax.legend(frameon=False)
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig(OUT / "pypi_metadata_shares.png", dpi=120)
print(rel[["yr", "releases", "packages", "share_requires_dist", "share_wheel"]].to_string(index=False))
# Finding: requires_dist covers about half of 2019 releases and four in five by 2024, so the
# graph falls back to an earlier release's metadata when the latest one has none.

# %% [markdown]
# ## deps.dev snapshots

# %%
snaps = pd.read_csv(OUT / "depsdev_snapshots.csv", parse_dates=["Time"])
print(f"{len(snaps)} snapshots, {snaps['Time'].min():%Y-%m-%d} to {snaps['Time'].max():%Y-%m-%d}")
print("median gap (days):", snaps["Time"].sort_values().diff().dt.days.median())
# Finding: snapshots start 2022-05, so deps.dev cannot supply graphs for 2019-2021 snapshots,
# and its PyPIRequirements table has no snapshots before 2026 (see DECISIONS.md, Phase 2).

# %% [markdown]
# ## OSV: what "first seen" means

# %%
osv = json.loads((OUT / "osv_audit.json").read_text())
for k in ["entries_non_malicious", "groups", "malicious_entries",
          "share_multi_with_published_diff_gt_30d", "median_published_diff_days"]:
    print(f"{k:45s} {osv[k]}")
years = pd.Series(osv["groups_by_first_seen_year"]).astype(int)
years.index = years.index.astype(int)
fig, ax = plt.subplots(figsize=(9, 3.2))
ax.bar(years.index, years.values, color="#3b6ea5")
ax.set_title("Advisory groups by first-seen year (PyPI, non-malicious)")
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig(OUT / "osv_groups_by_year.png", dpi=120)
# Finding: aliases of one vulnerability are often published months apart, so advisories are
# grouped across aliases and the earliest date wins; otherwise one vulnerability would label a
# package positive twice and leak through "past advisories" features.

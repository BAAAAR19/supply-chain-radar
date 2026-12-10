"""Monthly feature drift: population stability index (PSI) of each feature, live vs training.

    python -m monitoring.drift --live data/live --train data/training_set

PSI < 0.1 stable, 0.1-0.25 moderate shift, > 0.25 large shift (alert). Bins are deciles of the
training distribution; missing values get their own bin, so a source going dark shows up as
drift instead of disappearing.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from ml import features as F

ALERT = 0.25


def psi(expected: pd.Series, actual: pd.Series, bins: int = 10) -> float:
    e = expected.astype(float)
    a = actual.astype(float)
    edges = np.unique(np.nanquantile(e.dropna(), np.linspace(0, 1, bins + 1)))
    if len(edges) < 2:
        edges = np.array([-np.inf, np.inf])
    edges[0], edges[-1] = -np.inf, np.inf

    def dist(x: pd.Series) -> np.ndarray:
        counts = np.histogram(x.dropna(), bins=edges)[0].astype(float)
        counts = np.append(counts, x.isna().sum())
        return np.clip(counts / max(len(x), 1), 1e-6, None)

    p, q = dist(e), dist(a)
    return float(np.sum((q - p) * np.log(q / p)))


def drift_table(train: pd.DataFrame, live: pd.DataFrame) -> pd.DataFrame:
    rows = [
        {"feature": f, "psi": psi(train[f], live[f])}
        for f in F.FEATURES
        if f in train and f in live
    ]
    out = pd.DataFrame(rows).sort_values("psi", ascending=False)
    out["status"] = pd.cut(
        out["psi"], [-np.inf, 0.1, ALERT, np.inf], labels=["stable", "moderate", "large"]
    )
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--live", default="data/live")
    p.add_argument("--train", default="data/training_set")
    p.add_argument("--out", default="results/drift.json")
    args = p.parse_args()
    train = pd.read_parquet(args.train)
    train = train[train["role"] == "train"]
    live = pd.read_parquet(args.live)
    table = drift_table(train, live)
    Path(args.out).parent.mkdir(exist_ok=True)
    Path(args.out).write_text(
        json.dumps(table.astype({"status": str}).to_dict("records"), indent=2)
    )
    print(table.to_string(index=False))
    large = table[table["psi"] > ALERT]
    if len(large):
        print(f"ALERT: {len(large)} features shifted sharply: {', '.join(large['feature'])}")


if __name__ == "__main__":
    main()

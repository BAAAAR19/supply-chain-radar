import numpy as np
import pandas as pd

from ml import features as F
from ml.metrics import precision_at_k, ranking_metrics, recall_at_k, within_decile_pr_auc
from ml.train import forward_folds, snapshot_percentile

DATES = ["2019-12-31", "2020-06-30", "2020-12-31", "2021-06-30", "2021-12-31", "2022-06-30"]


def test_forward_folds_never_use_open_label_windows():
    folds = forward_folds(DATES)
    assert [f.eval_date for f in folds] == ["2021-06-30", "2021-12-31", "2022-06-30"]
    for f in folds:
        for d in f.train_dates:
            # every training label window (d, d + 12 months] closed by the evaluation date
            assert pd.Timestamp(d) + pd.DateOffset(months=12) <= pd.Timestamp(f.eval_date)


def test_precision_recall_at_k():
    y = np.array([1, 0, 1, 0, 0])
    s = np.array([0.9, 0.8, 0.7, 0.1, 0.0])
    assert precision_at_k(y, s, 2) == 0.5
    assert recall_at_k(y, s, 3) == 1.0
    m = ranking_metrics(y, s)
    assert 0 < m["pr_auc"] <= 1 and m["positives"] == 2


def test_within_decile_has_ten_bins():
    rng = np.random.default_rng(0)
    df = pd.DataFrame(
        {
            "score": rng.random(1000),
            "y": rng.random(1000) < 0.1,
            "downloads_12m": rng.lognormal(8, 2, 1000),
        }
    )
    out = within_decile_pr_auc(df.assign(y=df["y"].astype(int)), "score")
    assert len(out) == 10 and out["rows"].sum() == 1000


def test_percentile_is_within_snapshot():
    df = pd.DataFrame({"snapshot_date": ["a", "a", "b", "b"]})
    pct = snapshot_percentile(df, np.array([1.0, 2.0, 100.0, 200.0]))
    assert list(pct) == [0.5, 1.0, 0.5, 1.0]


def test_feature_families_are_disjoint_and_described():
    assert len(F.FEATURES) == len(set(F.FEATURES))
    assert set(F.FEATURES) <= set(F.DESCRIPTIONS)
    assert not set(F.GH_ARCHIVE) & set(F.FALLBACK_FEATURES)
    assert "repo_mapped" not in F.FEATURES and "repo_confidence" not in F.FEATURES

"""Ranking and calibration metrics for a rare-event watchlist."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss


def precision_at_k(y: np.ndarray, score: np.ndarray, k: int) -> float:
    k = min(k, len(y))
    top = np.argsort(-score, kind="stable")[:k]
    return float(y[top].mean()) if k else float("nan")


def recall_at_k(y: np.ndarray, score: np.ndarray, k: int) -> float:
    pos = y.sum()
    if pos == 0:
        return float("nan")
    top = np.argsort(-score, kind="stable")[: min(k, len(y))]
    return float(y[top].sum() / pos)


def pr_auc(y: np.ndarray, score: np.ndarray) -> float:
    if y.sum() == 0 or y.sum() == len(y):
        return float("nan")
    return float(average_precision_score(y, score))


def ranking_metrics(y: np.ndarray, score: np.ndarray) -> dict[str, float]:
    return {
        "pr_auc": pr_auc(y, score),
        "p_at_100": precision_at_k(y, score, 100),
        "p_at_1000": precision_at_k(y, score, 1000),
        "r_at_1000": recall_at_k(y, score, 1000),
        "positives": float(y.sum()),
        "rows": float(len(y)),
        "base_rate": float(y.mean()),
    }


def within_decile_pr_auc(
    df: pd.DataFrame, score_col: str, y_col: str = "y", pop_col: str = "downloads_12m"
) -> pd.DataFrame:
    """PR-AUC inside each popularity decile: does the score know more than popularity?"""
    d = df[[score_col, y_col, pop_col]].copy()
    d["decile"] = pd.qcut(d[pop_col].rank(method="first"), 10, labels=False) + 1
    rows = []
    for dec in sorted(d["decile"].unique()):
        g = d[d["decile"] == dec]
        y = g[y_col].to_numpy()
        rows.append(
            {
                "decile": int(dec),
                "rows": len(g),
                "positives": int(y.sum()),
                "base_rate": float(y.mean()),
                "pr_auc": pr_auc(y, g[score_col].to_numpy()),
            }
        )
    return pd.DataFrame(rows)


def calibration_table(y: np.ndarray, prob: np.ndarray, bins: int = 10) -> pd.DataFrame:
    """Reliability table with equal-count bins (rare events make equal-width bins empty)."""
    d = pd.DataFrame({"y": y, "p": prob})
    d["bin"] = pd.qcut(d["p"].rank(method="first"), bins, labels=False)
    t = d.groupby("bin").agg(
        mean_predicted=("p", "mean"), observed_rate=("y", "mean"), rows=("y", "size")
    )
    return t.reset_index()


def brier(y: np.ndarray, prob: np.ndarray) -> float:
    return float(brier_score_loss(y, prob))

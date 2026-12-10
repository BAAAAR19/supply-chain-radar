## Validation (2023-06-30 snapshot, labels to 2024-06-30)

| model | pr_auc | p_at_100 | p_at_1000 | r_at_1000 |
|---|---|---|---|---|
| B1 popularity (downloads 12m) | 0.0507 | 0.1600 | 0.0670 | 0.2271 |
| B2 logistic (log downloads + age) | 0.0518 | 0.1800 | 0.0650 | 0.2203 |
| B3 past advisories | 0.1981 | 0.4600 | 0.1420 | 0.4814 |
| LightGBM (all features) | 0.2685 | 0.5700 | 0.1620 | 0.5492 |
| LightGBM fallback (no GH Archive) | 0.2556 | 0.5100 | 0.1540 | 0.5220 |

Brier score (calibrated): 0.00145

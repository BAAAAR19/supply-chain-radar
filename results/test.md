## Test (2024-06-30 snapshot, labels to 2025-06-30) - run once

| model | pr_auc | p_at_100 | p_at_1000 | r_at_1000 |
|---|---|---|---|---|
| B1 popularity (downloads 12m) | 0.0396 | 0.1400 | 0.0540 | 0.2053 |
| B2 logistic (log downloads + age) | 0.0403 | 0.1400 | 0.0520 | 0.1977 |
| B3 past advisories | 0.2805 | 0.5100 | 0.1440 | 0.5475 |
| LightGBM (all features) | 0.3341 | 0.6100 | 0.1540 | 0.5856 |
| LightGBM fallback (no GH Archive) | 0.3186 | 0.5900 | 0.1470 | 0.5589 |

Brier score (calibrated): 0.00103

"""ЛР4: чи значуща різниця між моделями на тесті (парний бутстреп і тест Мак-Немара).

Парний бутстреп: ті самі 1000 випадкових вибірок тесту оцінюються обома моделями, рахується різниця PR AUC.
p-значення двостороннє: частка вибірок, де різниця має протилежний знак, помножена на 2.
Мак-Немар порівнює помилки двох моделей на одних і тих самих коментарях при їхніх порогах.
"""
import json

import numpy as np
from scipy.stats import chi2
from sklearn.metrics import average_precision_score

from ml.config import ARTIFACTS, REPORTS, SEED
from ml.data import load, targets
from ml.metrics import any_score
from experiments.common import save

PAIRS = [("bert", "lr"), ("lr", "lgbm"), ("bert", "lgbm"), ("onnx", "bert")]
N = 1000


def mcnemar(y, a, b):
    ea, eb = a != y, b != y
    n01 = int((~ea & eb).sum())
    n10 = int((ea & ~eb).sum())
    stat = (abs(n01 - n10) - 1) ** 2 / max(n01 + n10, 1)
    return {"only_b_wrong": n01, "only_a_wrong": n10, "chi2": float(stat), "p": float(chi2.sf(stat, 1))}


def main():
    y = targets(load("test")).max(axis=1)
    p = {k: any_score(np.load(ARTIFACTS / f"pred_test_{k}.npy")) for k in ("bert", "lr", "lgbm", "onnx")}
    thr = {k: json.loads((REPORTS / f"{k}.json").read_text())["test"]["any"]["threshold"] for k in p}
    rng = np.random.default_rng(SEED)
    boot = {k: [] for k in p}
    for _ in range(N):
        idx = rng.integers(0, len(y), len(y))
        for k in p:
            boot[k].append(average_precision_score(y[idx], p[k][idx]))
    boot = {k: np.array(v) for k, v in boot.items()}
    out = {"n_test": int(len(y)), "bootstrap": N, "models": {}, "pairs": []}
    for k in p:
        out["models"][k] = {"pr_auc": float(average_precision_score(y, p[k])), "ci95": [float(np.percentile(boot[k], 2.5)), float(np.percentile(boot[k], 97.5))]}
    for a, b in PAIRS:
        d = boot[a] - boot[b]
        pv = min(1.0, 2 * min((d <= 0).mean(), (d >= 0).mean()))
        out["pairs"].append({
            "a": a, "b": b,
            "diff": float(average_precision_score(y, p[a]) - average_precision_score(y, p[b])),
            "diff_ci95": [float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))],
            "p_bootstrap": float(max(pv, 1 / N)) if pv > 0 else f"< {1 / N}",
            "mcnemar": mcnemar(y, (p[a] >= thr[a]).astype(int), (p[b] >= thr[b]).astype(int)),
        })
        print(out["pairs"][-1], flush=True)
    save("significance", out)


if __name__ == "__main__":
    main()

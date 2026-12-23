"""Перекалібрування порогу на свіжих даних: поріг підбирається на половині тесту Kaggle, перевіряється на іншій половині."""
import numpy as np
import pandas as pd
from sklearn.metrics import precision_recall_curve

from experiments.common import ROOT, save

REPEATS = 5


def metrics(y, s, t):
    p = s >= t
    tp = int((p & (y == 1)).sum())
    fp = int((p & (y == 0)).sum())
    fn = int((~p & (y == 1)).sum())
    tn = int((~p & (y == 0)).sum())
    precision = tp / (tp + fp)
    recall = tp / (tp + fn)
    return {"threshold": float(t), "tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall), "fpr": fp / (fp + tn)}


def best_threshold(y, s):
    p, r, t = precision_recall_curve(y, s)
    f = 2 * p * r / np.maximum(p + r, 1e-12)
    return float(t[f[:-1].argmax()])


def main():
    y = pd.read_parquet(ROOT / "data" / "processed" / "test.parquet")["any"].to_numpy()
    yv = pd.read_parquet(ROOT / "data" / "processed" / "val.parquet")["any"].to_numpy()
    s = np.load(ROOT / "ml" / "artifacts" / "pred_test_onnx.npy").max(axis=1)
    sv = np.load(ROOT / "ml" / "artifacts" / "pred_val_bert.npy").max(axis=1)
    t0 = best_threshold(yv, sv)
    out = {"n_test": int(len(y)), "val_threshold": t0, "val": metrics(yv, sv, t0), "test_val_threshold": metrics(y, s, t0), "splits": []}
    for seed in range(REPEATS):
        idx = np.random.default_rng(seed).permutation(len(y))
        a, b = idx[: len(y) // 2], idx[len(y) // 2:]
        t = best_threshold(y[a], s[a])
        out["splits"].append({"seed": seed, "calib": metrics(y[a], s[a], t), "holdout": metrics(y[b], s[b], t),
                              "holdout_old": metrics(y[b], s[b], t0)})
        print(seed, round(t, 3), round(out["splits"][-1]["holdout"]["f1"], 4), flush=True)
    h = [x["holdout"] for x in out["splits"]]
    out["holdout_mean"] = {k: float(np.mean([x[k] for x in h])) for k in ("threshold", "precision", "recall", "f1", "fpr", "tp", "fp", "fn", "tn")}
    out["holdout_std"] = {k: float(np.std([x[k] for x in h])) for k in ("threshold", "precision", "recall", "f1", "fpr")}
    hi = (s >= 0.9) & (y == 0)
    out["high_score_negatives"] = int(hi.sum())
    save("recalib", out)


if __name__ == "__main__":
    main()

"""Метрики, пороги і довірчі інтервали."""
import numpy as np
from sklearn.metrics import average_precision_score, f1_score, precision_recall_curve, roc_auc_score

from ml.config import LABELS, SEED


def any_score(p):
    return p.max(axis=1)


def best_threshold(y, p):
    prec, rec, thr = precision_recall_curve(y, p)
    f1 = 2 * prec * rec / np.clip(prec + rec, 1e-9, None)
    i = int(np.nanargmax(f1[:-1]))
    return float(thr[i])


def thresholds(y_val, p_val):
    t = {lab: best_threshold(y_val[:, i], p_val[:, i]) for i, lab in enumerate(LABELS)}
    t["any"] = best_threshold(y_val.max(axis=1), any_score(p_val))
    return t


def report(y, p, thr):
    out = {}
    cols = [(lab, y[:, i], p[:, i]) for i, lab in enumerate(LABELS)] + [("any", y.max(axis=1), any_score(p))]
    for lab, yy, pp in cols:
        pred = (pp >= thr[lab]).astype(int)
        tn = int(((pred == 0) & (yy == 0)).sum())
        fp = int(((pred == 1) & (yy == 0)).sum())
        out[lab] = {
            "roc_auc": float(roc_auc_score(yy, pp)),
            "pr_auc": float(average_precision_score(yy, pp)),
            "f1": float(f1_score(yy, pred)),
            "precision": float((pred & (yy == 1)).sum() / max(pred.sum(), 1)),
            "recall": float((pred & (yy == 1)).sum() / max((yy == 1).sum(), 1)),
            "fpr": fp / max(fp + tn, 1),
            "threshold": thr[lab],
        }
    out["macro_roc_auc"] = float(np.mean([out[l]["roc_auc"] for l in LABELS]))
    out["macro_pr_auc"] = float(np.mean([out[l]["pr_auc"] for l in LABELS]))
    return out


def bootstrap(y, p, thr, n=1000):
    rng = np.random.default_rng(SEED)
    ya = y.max(axis=1)
    pa = any_score(p)
    m = len(ya)
    vals = {"pr_auc": [], "f1": [], "macro_roc_auc": []}
    for _ in range(n):
        idx = rng.integers(0, m, m)
        yy, pp = ya[idx], pa[idx]
        vals["pr_auc"].append(average_precision_score(yy, pp))
        vals["f1"].append(f1_score(yy, (pp >= thr["any"]).astype(int)))
        vals["macro_roc_auc"].append(np.mean([roc_auc_score(y[idx, i], p[idx, i]) for i in range(len(LABELS))]))
    return {k: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))] for k, v in vals.items()}

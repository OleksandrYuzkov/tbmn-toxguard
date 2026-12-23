"""Крок 2: базовий метод TF-IDF + логістична регресія."""
import json
import time

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.model_selection import StratifiedKFold

from ml.config import ARTIFACTS, LABELS, REPORTS, SEED
from ml.data import load, targets
from ml.metrics import any_score, bootstrap, report, thresholds

GRID = [0.25, 1.0, 4.0, 16.0]


def vectorizer():
    return TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_features=200_000, sublinear_tf=True, strip_accents="unicode")


def fit(x, y, c):
    return [LogisticRegression(C=c, class_weight="balanced", solver="liblinear", max_iter=1000).fit(x, y[:, i])
            for i in range(len(LABELS))]


def predict(models, x):
    return np.column_stack([m.predict_proba(x)[:, 1] for m in models])


def cv_grid(train):
    y = targets(train)
    folds = StratifiedKFold(5, shuffle=True, random_state=SEED)
    rows = []
    for c in GRID:
        scores = []
        for k, (a, b) in enumerate(folds.split(train, train["any"])):
            vec = vectorizer()
            xa = vec.fit_transform(train["text"].iloc[a])
            xb = vec.transform(train["text"].iloc[b])
            p = predict(fit(xa, y[a], c), xb)
            scores.append(average_precision_score(y[b].max(axis=1), any_score(p)))
        rows.append({"C": c, "pr_auc_mean": float(np.mean(scores)), "pr_auc_std": float(np.std(scores)), "folds": scores})
        print(f"C={c}: PR-AUC(any) {np.mean(scores):.4f} +- {np.std(scores):.4f}")
    return rows


def learning_curve(train, val, c):
    y, yv = targets(train), targets(val)
    rows = []
    for frac in (0.05, 0.1, 0.25, 0.5, 1.0):
        part = train.sample(frac=frac, random_state=SEED) if frac < 1 else train
        vec = vectorizer()
        x = vec.fit_transform(part["text"])
        ms = fit(x, y[part.index], c)
        tr_ap = average_precision_score(y[part.index].max(axis=1), any_score(predict(ms, x)))
        va_ap = average_precision_score(yv.max(axis=1), any_score(predict(ms, vec.transform(val["text"]))))
        rows.append({"n": len(part), "train_pr_auc": float(tr_ap), "val_pr_auc": float(va_ap)})
        print(rows[-1])
    return rows


def main():
    train, val, test = load("train"), load("val"), load("test")
    grid = cv_grid(train)
    best = max(grid, key=lambda r: r["pr_auc_mean"])["C"]
    t0 = time.time()
    vec = vectorizer()
    x = vec.fit_transform(train["text"])
    models = fit(x, targets(train), best)
    train_time = time.time() - t0
    thr = thresholds(targets(val), predict(models, vec.transform(val["text"])))
    t0 = time.time()
    p_test = predict(models, vec.transform(test["text"]))
    per_item = (time.time() - t0) / len(test)
    np.save(ARTIFACTS / "pred_test_lr.npy", p_test)
    np.save(ARTIFACTS / "pred_val_lr.npy", predict(models, vec.transform(val["text"])))
    joblib.dump({"vectorizer": vec, "models": models, "thresholds": thr}, ARTIFACTS / "lr.joblib", compress=3)
    res = {
        "name": "TF-IDF + LR",
        "best_params": {"C": best},
        "grid": grid,
        "learning_curve": learning_curve(train, val, best),
        "test": report(targets(test), p_test, thr),
        "ci": bootstrap(targets(test), p_test, thr),
        "train_time_s": train_time,
        "predict_ms": per_item * 1000,
        "size_mb": (ARTIFACTS / "lr.joblib").stat().st_size / 2**20,
    }
    (REPORTS / "lr.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("best_params", "train_time_s", "predict_ms", "size_mb", "ci")}, indent=2))
    print("test any", res["test"]["any"], "macro ROC", res["test"]["macro_roc_auc"])


if __name__ == "__main__":
    main()

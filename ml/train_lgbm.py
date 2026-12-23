"""Крок 3а: LightGBM (ансамбль дерев) на TF-IDF і простих ознаках."""
import json
import time

import joblib
import lightgbm as lgb
import numpy as np
import optuna
import scipy.sparse as sp
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import average_precision_score

from ml.config import ARTIFACTS, LABELS, REPORTS, SEED
from ml.data import load, targets
from ml.metrics import bootstrap, report, thresholds
from ml.text import FEATURE_NAMES, features

TRIALS = 15
SEARCH_N = 60_000


def matrix(vec, texts, raw):
    return sp.hstack([vec.transform(texts), sp.csr_matrix(np.array([features(t) for t in raw], dtype=np.float32))]).tocsr()


def params(trial=None, **fixed):
    p = {"objective": "binary", "learning_rate": 0.1, "n_estimators": 2000, "num_leaves": 63, "min_child_samples": 20,
         "colsample_bytree": 0.3, "subsample": 0.8, "subsample_freq": 1, "reg_lambda": 1.0, "random_state": SEED,
         "n_jobs": 8, "verbose": -1}
    if trial is not None:
        p.update(num_leaves=trial.suggest_int("num_leaves", 15, 255, log=True),
                 min_child_samples=trial.suggest_int("min_child_samples", 5, 100, log=True),
                 colsample_bytree=trial.suggest_float("colsample_bytree", 0.1, 0.8),
                 reg_lambda=trial.suggest_float("reg_lambda", 1e-3, 10, log=True))
    p.update(fixed)
    return p


RARE = 0.02
MIN_ITER = 20


def fit_one(p, xa, ya, xb, yb):
    pos = ya.mean()
    spw = min((1 - pos) / max(pos, 1e-6), 50)
    if pos >= RARE:
        m = lgb.LGBMClassifier(**p, scale_pos_weight=spw)
        m.fit(xa, ya, eval_set=[(xb, yb)], eval_metric="average_precision", callbacks=[lgb.early_stopping(50, verbose=False)])
        if m.best_iteration_ >= MIN_ITER:
            return m
    return fit_rare(p, xa, ya, xb, yb, spw)


def fit_rare(p, xa, ya, xb, yb, spw):
    """Рідкісні мітки: зупинка за logloss (AP на кількох сотнях позитивів надто шумна) і крупніші листки."""
    q = {**p, "min_child_samples": max(p["min_child_samples"], 50)}
    m = lgb.LGBMClassifier(**q, scale_pos_weight=spw)
    m.fit(xa, ya, eval_set=[(xb, yb)], eval_metric="binary_logloss",
          callbacks=[lgb.early_stopping(100, first_metric_only=True, verbose=False)])
    return m


def main():
    train, val, test = load("train"), load("val"), load("test")
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=3, max_features=50_000, sublinear_tf=True, strip_accents="unicode")
    vec.fit(train["text"])
    names = list(vec.get_feature_names_out()) + FEATURE_NAMES
    xtr, xva, xte = (matrix(vec, d["text"], d["text"]) for d in (train, val, test))
    ytr, yva, yte = targets(train), targets(val), targets(test)

    rng = np.random.default_rng(SEED)
    sub = rng.choice(xtr.shape[0], SEARCH_N, replace=False)
    yany_tr, yany_va = ytr.max(axis=1), yva.max(axis=1)

    def objective(trial):
        m = fit_one(params(trial), xtr[sub], yany_tr[sub], xva, yany_va)
        trial.set_user_attr("best_iter", int(m.best_iteration_))
        return average_precision_score(yany_va, m.predict_proba(xva)[:, 1])

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=SEED))
    study.optimize(objective, n_trials=TRIALS)
    trials = [{**t.params, "val_pr_auc": t.value, "best_iter": t.user_attrs["best_iter"]} for t in study.trials]
    print("найкращі", study.best_params, study.best_value, flush=True)

    t0 = time.time()
    best = params(**study.best_params)
    models = [fit_one(best, xtr, ytr[:, i], xva, yva[:, i]) for i in range(len(LABELS))]
    train_time = time.time() - t0
    finish(vec, names, models, study.best_params, trials, train_time, xva, yva, test, yte)


def finish(vec, names, models, best_params, trials, train_time, xva, yva, test, yte, extra=None):
    p_val = np.column_stack([m.predict_proba(xva)[:, 1] for m in models])
    thr = thresholds(yva, p_val)
    t0 = time.time()
    xte2 = matrix(vec, test["text"], test["text"])
    p_test = np.column_stack([m.predict_proba(xte2)[:, 1] for m in models])
    per_item = (time.time() - t0) / len(test)
    np.save(ARTIFACTS / "pred_val_lgbm.npy", p_val)
    np.save(ARTIFACTS / "pred_test_lgbm.npy", p_test)
    joblib.dump({"vectorizer": vec, "models": models, "thresholds": thr}, ARTIFACTS / "lgbm.joblib", compress=3)
    gain = np.sum([m.booster_.feature_importance("gain") for m in models], axis=0)
    top = np.argsort(-gain)[:25]
    res = {
        "name": "LightGBM",
        "best_params": best_params,
        "grid": trials,
        "iterations": [int(m.best_iteration_) for m in models],
        "importance": [{"feature": names[i], "gain": float(gain[i])} for i in top],
        "engineered_importance": {n: float(gain[len(names) - len(FEATURE_NAMES) + k]) for k, n in enumerate(FEATURE_NAMES)},
        "test": report(yte, p_test, thr),
        "ci": bootstrap(yte, p_test, thr),
        "train_time_s": train_time,
        "rare_rule": {"positive_rate_below": RARE, "min_iterations": MIN_ITER, "stop_metric": "binary_logloss", "min_child_samples": 50},
        **(extra or {}),
        "predict_ms": per_item * 1000,
        "size_mb": (ARTIFACTS / "lgbm.joblib").stat().st_size / 2**20,
    }
    (REPORTS / "lgbm.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print("test any", res["test"]["any"], "macro ROC", res["test"]["macro_roc_auc"], "CI", res["ci"])


def repair():
    """Перенавчає лише моделі міток, для яких спрацьовує правило рідкісних міток; решта береться зі збереженого артефакту."""
    old = json.loads((REPORTS / "lgbm.json").read_text(encoding="utf-8"))
    art = joblib.load(ARTIFACTS / "lgbm.joblib")
    train, val, test = load("train"), load("val"), load("test")
    vec = art["vectorizer"]
    names = list(vec.get_feature_names_out()) + FEATURE_NAMES
    xtr, xva = matrix(vec, train["text"], train["text"]), matrix(vec, val["text"], val["text"])
    ytr, yva, yte = targets(train), targets(val), targets(test)
    best = params(**old["best_params"])
    models, refit, t0 = list(art["models"]), [], time.time()
    for i, m in enumerate(models):
        if ytr[:, i].mean() < RARE or m.best_iteration_ < MIN_ITER:
            spw = min((1 - ytr[:, i].mean()) / max(ytr[:, i].mean(), 1e-6), 50)
            print("перенавчання", LABELS[i], "було ітерацій", m.best_iteration_, flush=True)
            models[i] = fit_rare(best, xtr, ytr[:, i], xva, yva[:, i], spw)
            refit.append({"label": LABELS[i], "old_iterations": int(m.best_iteration_), "new_iterations": int(models[i].best_iteration_),
                          "old_test_pr_auc": old["test"][LABELS[i]]["pr_auc"], "old_test_roc_auc": old["test"][LABELS[i]]["roc_auc"]})
    refit_time = time.time() - t0
    finish(vec, names, models, old["best_params"], old["grid"], old["train_time_s"] + refit_time, xva, yva, test, yte,
           extra={"refit": refit, "refit_time_s": refit_time, "first_train_time_s": old["train_time_s"]})


if __name__ == "__main__":
    import sys
    repair() if "--repair" in sys.argv else main()

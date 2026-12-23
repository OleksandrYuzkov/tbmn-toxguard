"""ЛР4: стійкість моделей до спотворень і якість від обсягу навчальних даних.

python -m experiments.ml_exp robust     # 3 види спотворень x 4 рівні x 5 повторів, LR і DistilBERT
python -m experiments.ml_exp size_lr    # LR на 1-100 % train, 5 випадкових підвибірок
python -m experiments.ml_exp size_bert  # DistilBERT на 5k, 20k, 60k текстів, 5 підвибірок
python -m experiments.ml_exp adversarial  # змагальні приклади і захист (experiments/adversarial.py)
"""
import json
import re
import sys
import time

import joblib
import numpy as np
import torch
from sklearn.metrics import average_precision_score
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from ml.config import ARTIFACTS, BERT_NAME, SEED
from ml.data import load, targets
from ml.metrics import any_score, thresholds
from ml.text import LEET
from ml import train_bert, train_lr
from experiments.common import RESULTS, save

N_SUB = 10_000
LEVELS = {
    "typos": [0.0, 0.03, 0.06, 0.12, 0.25],
    "leet": [0.0, 0.2, 0.4, 0.6, 0.9],
    "spacing": [0.0, 0.1, 0.25, 0.5, 0.9],
}
REPEATS = 5
KEYS = "qwertyuiopasdfghjklzxcvbnm"


def subset(test):
    rng = np.random.default_rng(SEED)
    pos = np.flatnonzero(test["any"].values == 1)
    neg = np.flatnonzero(test["any"].values == 0)
    k = round(N_SUB * len(pos) / len(test))
    idx = np.sort(np.concatenate([rng.choice(pos, k, replace=False), rng.choice(neg, N_SUB - k, replace=False)]))
    return test.iloc[idx].reset_index(drop=True)


def typo_word(w, rng):
    i = int(rng.integers(len(w)))
    op = rng.integers(4)
    if op == 0 and len(w) > 1:
        i = min(i, len(w) - 2)
        return w[:i] + w[i + 1] + w[i] + w[i + 2:]
    if op == 1 and len(w) > 2:
        return w[:i] + w[i + 1:]
    if op == 2:
        return w[:i] + KEYS[rng.integers(26)] + w[i:]
    return w[:i] + KEYS[rng.integers(26)] + w[i + 1:]


def distort(text, kind, level, rng):
    """Спотворює кожне слово від 4 літер з імовірністю level."""
    if level == 0:
        return text

    def one(m):
        w = m.group(0)
        if rng.random() >= level:
            return w
        if kind == "typos":
            return typo_word(w, rng)
        if kind == "leet":
            return w.lower().translate(LEET)
        return " ".join(w)

    return re.sub(r"[A-Za-z]{4,}", one, text)


def metrics(y, p, thr):
    ya, pa = y.max(axis=1), any_score(p)
    pred = pa >= thr
    return {
        "pr_auc": float(average_precision_score(ya, pa)),
        "recall": float((pred & (ya == 1)).sum() / max((ya == 1).sum(), 1)),
        "fpr": float((pred & (ya == 0)).sum() / max((ya == 0).sum(), 1)),
    }


class Bert:
    def __init__(self, path=ARTIFACTS / "bert"):
        self.tok = AutoTokenizer.from_pretrained(path)
        self.model = AutoModelForSequenceClassification.from_pretrained(path).to(train_bert.DEV).eval()
        self.thr = json.loads((path / "thresholds.json").read_text())["any"]

    def __call__(self, texts):
        ids, mask = train_bert.encode(self.tok, texts)
        return train_bert.predict(self.model, ids, mask)


class LR:
    def __init__(self):
        d = joblib.load(ARTIFACTS / "lr.joblib")
        self.vec, self.models, self.thr = d["vectorizer"], d["models"], d["thresholds"]["any"]

    def __call__(self, texts):
        return train_lr.predict(self.models, self.vec.transform(texts))


def robust():
    test = subset(load("test"))
    y = targets(test)
    models = {"lr": LR(), "bert": Bert()}
    out = {"n": len(test), "positives": int(y.max(axis=1).sum()), "levels": LEVELS, "repeats": REPEATS, "runs": []}
    for kind, levels in LEVELS.items():
        for level in levels:
            for r in range(REPEATS if level > 0 else 1):
                rng = np.random.default_rng(SEED + r)
                texts = [distort(t, kind, level, rng) for t in test["text"]]
                for name, m in models.items():
                    t0 = time.time()
                    row = {"kind": kind, "level": level, "repeat": r, "model": name, **metrics(y, m(texts), m.thr)}
                    row["time_s"] = time.time() - t0
                    out["runs"].append(row)
                    print(row, flush=True)
    out["examples"] = {k: distort("You are a stupid idiot and nobody likes your edits", k, 0.6, np.random.default_rng(1)) for k in LEVELS}
    save("robust", out)


def size_lr():
    train, val, test = load("train"), load("val"), load("test")
    ytr, yva, yte = targets(train), targets(val), targets(test)
    out = {"runs": []}
    for frac in (0.01, 0.05, 0.1, 0.25, 0.5, 1.0):
        for r in range(REPEATS):
            idx = np.sort(np.random.default_rng(SEED + r).choice(len(train), int(len(train) * frac), replace=False))
            t0 = time.time()
            vec = train_lr.vectorizer()
            x = vec.fit_transform(train["text"].iloc[idx])
            ms = train_lr.fit(x, ytr[idx], 4.0)
            thr = thresholds(yva, train_lr.predict(ms, vec.transform(val["text"])))["any"]
            p = train_lr.predict(ms, vec.transform(test["text"]))
            row = {"model": "lr", "n": len(idx), "frac": frac, "repeat": r, **metrics(yte, p, thr), "time_s": time.time() - t0}
            out["runs"].append(row)
            print(row, flush=True)
            if frac == 1.0:
                out["note"] = "на 100 % підвибірка одна й та сама, liblinear детермінований, тому розкиду немає"
                break
    save("size_lr", out)


def size_bert():
    tok = AutoTokenizer.from_pretrained(BERT_NAME)
    train, val, test = load("train"), load("val"), subset(load("test"))
    tr_ids, tr_mask = train_bert.encode(tok, train["text"])
    va_ids, va_mask = train_bert.encode(tok, val["text"])
    te_ids, te_mask = train_bert.encode(tok, test["text"])
    ytr, yva, yte = targets(train), targets(val), targets(test)
    out = {"test_n": len(test), "epochs": 1, "lr": 5e-5, "runs": []}
    for n in (5_000, 20_000, 60_000):
        for r in range(REPEATS):
            idx = torch.tensor(np.random.default_rng(SEED + r).choice(len(tr_ids), n, replace=False))
            t0 = time.time()
            m, _ = train_bert.train(tr_ids[idx], tr_mask[idx], ytr[idx.numpy()], 5e-5, 1)
            fit_s = time.time() - t0
            thr = thresholds(yva, train_bert.predict(m, va_ids, va_mask))["any"]
            row = {"model": "bert", "n": n, "repeat": r, **metrics(yte, train_bert.predict(m, te_ids, te_mask), thr), "time_s": fit_s}
            out["runs"].append(row)
            print(row, flush=True)
            del m
            torch.cuda.empty_cache()
    save("size_bert", out)


if __name__ == "__main__":
    if sys.argv[1] == "adversarial":
        from experiments.adversarial import main as adversarial
        adversarial()
    else:
        {"robust": robust, "size_lr": size_lr, "size_bert": size_bert}[sys.argv[1]]()

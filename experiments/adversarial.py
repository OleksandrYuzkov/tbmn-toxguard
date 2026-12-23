"""ЛР4, додаткове завдання: змагальні приклади проти моделі і захист.

Атака (чорна скринька, лише запити до моделі): для токсичного коментаря, який модель приховує, жадібно
змінюємо до 3 найважливіших слів (leetspeak, пробіли між літерами, кирилиця замість схожих латинських літер,
крапки всередині слова), поки оцінка не впаде нижче порогу. Людина читає текст так само.
Захист 1: нормалізація тексту перед моделлю. Захист 2: версія 1.1.0, дотренована на замаскованих текстах.

python -m experiments.adversarial
"""
import json
import re
import time
import unicodedata
from pathlib import Path

import numpy as np

from ml.config import SEED
from ml.data import load, targets
from ml.metrics import any_score
from experiments.common import ROOT, save
from experiments.ml_exp import LR, Bert, metrics, subset

N_TEXTS = 300
MAX_EDITS = 3
HOMO = str.maketrans({"a": "а", "e": "е", "o": "о", "i": "і", "c": "с", "p": "р", "x": "х", "y": "у"})
LEET = str.maketrans({"i": "1", "o": "0", "e": "3", "a": "@", "s": "$", "t": "7"})
WORD = re.compile(r"[A-Za-z]{3,}")


def variants(w):
    return [w.lower().translate(LEET), " ".join(w), w.translate(HOMO), w[0] + "." + w[1:]]


UNLEET = str.maketrans({"1": "i", "0": "o", "3": "e", "@": "a", "$": "s", "7": "t", "!": "i"})
UNHOMO = str.maketrans({v: k for k, v in {"a": "а", "e": "е", "o": "о", "i": "і", "c": "с", "p": "р", "x": "х", "y": "у",
                                          "A": "А", "E": "Е", "O": "О", "I": "І", "C": "С", "P": "Р", "X": "Х", "Y": "У"}.items()})
ZERO = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
SPACED = re.compile(r"\b(?:[A-Za-z0-9@$!] ){2,}[A-Za-z0-9@$!]\b")
MIXED = re.compile(r"(?<![\w@$!])(?=[A-Za-z0-9@$!.]*[A-Za-z])(?=[A-Za-z0-9@$!.]*[0-9@$!])[A-Za-z0-9@$!.]{2,}(?![\w@$!])")
DOT = re.compile(r"(?<=[A-Za-z])\.(?=[A-Za-z]{2,})")


def normalize(text):
    """Захист: прибирає типові прийоми маскування, не чіпаючи звичайних слів."""
    t = ZERO.sub("", unicodedata.normalize("NFKC", text)).translate(UNHOMO)
    t = SPACED.sub(lambda m: m.group(0).replace(" ", ""), t)
    t = DOT.sub("", t)
    return MIXED.sub(lambda m: m.group(0).translate(UNLEET), t)


def attack(model, text, thr):
    queries = 0
    cur = text
    edits = 0
    s0 = float(any_score(model([cur]))[0])
    queries += 1
    while edits < MAX_EDITS:
        words = list(WORD.finditer(cur))
        if not words:
            break
        drops = any_score(model([cur[:m.start()] + cur[m.end():] for m in words]))
        queries += len(words)
        best = None
        for k in np.argsort(drops)[:5]:
            m = words[k]
            cands = [cur[:m.start()] + v + cur[m.end():] for v in variants(m.group(0))]
            sc = any_score(model(cands))
            queries += len(cands)
            j = int(np.argmin(sc))
            if best is None or sc[j] < best[0]:
                best = (float(sc[j]), cands[j])
        cur = best[1]
        edits += 1
        if best[0] < thr:
            return {"ok": True, "edits": edits, "queries": queries, "score_before": s0, "score_after": best[0], "text": cur}
    return {"ok": False, "edits": edits, "queries": queries, "score_before": s0, "score_after": float(any_score(model([cur]))[0]), "text": cur}


def main():
    test = subset(load("test"))
    y = targets(test)
    lr, b1 = LR(), Bert()
    b2 = Bert(ROOT.parent / "_archive_lr3_extra" / "artifacts" / "bert_v2")
    models = {"lr": lr, "bert_v1": b1, "bert_v2": b2}
    tox = test[(test["any"] == 1) & test["text"].str.len().between(20, 300)].sample(frac=1, random_state=SEED)
    caught = tox[(any_score(lr(list(tox["text"]))) >= lr.thr) & (any_score(b1(list(tox["text"]))) >= b1.thr)].head(N_TEXTS)
    texts = list(caught["text"])
    out = {"n_texts": len(texts), "max_edits": MAX_EDITS, "attacks": {}, "defense": {}, "clean_cost": {}}
    adv = {}
    for name in ("lr", "bert_v1", "bert_v2"):
        m = models[name]
        t0 = time.time()
        rows = [attack(m, t, m.thr) for t in texts]
        adv[name] = [r["text"] for r in rows]
        ok = [r for r in rows if r["ok"]]
        out["attacks"][name] = {"success_rate": len(ok) / len(rows), "mean_edits": float(np.mean([r["edits"] for r in ok])) if ok else None,
                                "mean_queries": float(np.mean([r["queries"] for r in rows])), "time_s": time.time() - t0,
                                "examples": [{"before": t, "after": r["text"], "score_before": r["score_before"], "score_after": r["score_after"]}
                                             for t, r in list(zip(texts, rows))[:40] if r["ok"]][:6]}
        print(name, {k: v for k, v in out["attacks"][name].items() if k != "examples"}, flush=True)
    for target in ("lr", "bert_v1"):
        succ = [a for a, t in zip(adv[target], texts) if a != t]
        res = {}
        for name in ("lr", "bert_v1", "bert_v2"):
            m = models[name]
            raw = any_score(m(succ)) >= m.thr
            norm = any_score(m([normalize(a) for a in succ])) >= m.thr
            res[name] = {"caught_raw": float(raw.mean()), "caught_normalized": float(norm.mean())}
        out["defense"][f"attack_on_{target}"] = res
        print("defense", target, res, flush=True)
    for name in ("lr", "bert_v1"):
        m = models[name]
        out["clean_cost"][name] = {"plain": metrics(y, m(list(test["text"])), m.thr),
                                   "normalized": metrics(y, m([normalize(t) for t in test["text"]]), m.thr)}
        print("clean", name, out["clean_cost"][name], flush=True)
    out["normalize_examples"] = {a: normalize(a) for a in ["y0u @re @n 1d10t", "s t u p i d moron", "іdіоt", "f.uck off", "I scored 100 points in 2024", "covid19 and mp3 files"]}
    save("adversarial", out)


if __name__ == "__main__":
    main()

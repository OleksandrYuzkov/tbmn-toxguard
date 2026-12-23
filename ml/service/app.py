"""ML-сервіс: оцінка токсичності і пояснення для одного тексту."""
import json
import os
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from tokenizers import Tokenizer

from ml.text import clean

MODEL_DIR = Path(os.getenv("MODEL_DIR", Path(__file__).resolve().parent.parent / "artifacts" / "serve"))
CARD = json.loads((MODEL_DIR / "model_card.json").read_text(encoding="utf-8"))
LABELS = CARD["labels"]
THR = CARD["thresholds"]

tok = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
tok.enable_truncation(CARD["max_len"])
sess = ort.InferenceSession(str(MODEL_DIR / CARD["file"]), providers=["CPUExecutionProvider"])

app = FastAPI(title="ToxGuard ML service", version=CARD["version"])


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)


def probs(texts):
    enc = tok.encode_batch(texts)
    n = max(len(e.ids) for e in enc)
    ids = np.zeros((len(enc), n), dtype=np.int64)
    mask = np.zeros((len(enc), n), dtype=np.int64)
    for i, e in enumerate(enc):
        ids[i, : len(e.ids)] = e.ids
        mask[i, : len(e.ids)] = e.attention_mask
    logits = sess.run(None, {"input_ids": ids, "attention_mask": mask})[0]
    return 1 / (1 + np.exp(-logits))


def decision(p):
    any_p = float(p.max())
    labels = 0
    for i, lab in enumerate(LABELS):
        if p[i] >= THR[lab]:
            labels |= 1 << i
    return {
        "scoreBps": int(round(any_p * 10000)),
        "labels": labels,
        "probs": {lab: round(float(p[i]), 4) for i, lab in enumerate(LABELS)},
        "toxic": any_p >= THR["any"],
    }


@app.get("/health")
def health():
    return {"status": "ok", "modelId": CARD["modelId"]}


@app.get("/model")
def model():
    return CARD


@app.post("/predict")
def predict(body: TextIn):
    t0 = time.perf_counter()
    p = probs([clean(body.text)])[0]
    out = decision(p)
    out.update(modelId=CARD["modelId"], latencyMs=round((time.perf_counter() - t0) * 1000, 1))
    return out


@app.post("/explain")
def explain(body: TextIn, top: int = 6, samples: int = 300):
    """LIME: випадково прибираємо слова, вчимо зважену лінійну модель, її коефіцієнти і є внеском слів."""
    words = clean(body.text).split()
    if not words:
        raise HTTPException(422, "порожній текст")
    words = words[:80]
    rng = np.random.default_rng(0)
    n = len(words)
    masks = np.ones((samples + 1, n), dtype=bool)
    for k in range(1, samples + 1):
        drop = rng.integers(1, n + 1)
        masks[k, rng.choice(n, drop, replace=False)] = False
    texts = [" ".join(w for w, m in zip(words, row) if m) or "." for row in masks]
    p = np.concatenate([probs(texts[i:i + 64]).max(axis=1) for i in range(0, len(texts), 64)])
    dist = 1 - masks.sum(axis=1) / n
    weights = np.exp(-(dist ** 2) / 0.25 ** 2)
    x = masks.astype(float)
    xw = x * np.sqrt(weights)[:, None]
    yw = p * np.sqrt(weights)
    xw = np.hstack([xw, np.sqrt(weights)[:, None]])
    coef = np.linalg.solve(xw.T @ xw + 1e-2 * np.eye(n + 1), xw.T @ yw)[:n]
    order = np.argsort(-np.abs(coef))[:top]
    factors = [{"word": words[i], "weight": round(float(coef[i]), 4)} for i in order if abs(coef[i]) >= 0.005]
    return {"score": round(float(p[0]), 4), "factors": factors, "method": "LIME", "samples": samples}

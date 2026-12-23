"""Крок 5: експорт найкращої моделі в ONNX, квантування, хеш і картка моделі."""
import hashlib
import json
import shutil
import time

import numpy as np
import onnxruntime as ort
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModelForSequenceClassification

from ml.config import ARTIFACTS, LABELS, MAX_LEN, REPORTS
from ml.data import load, targets
from ml.metrics import bootstrap, report

SERVE = ARTIFACTS / "serve"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def export(src=ARTIFACTS / "bert", serve=SERVE):
    serve.mkdir(exist_ok=True)
    model = AutoModelForSequenceClassification.from_pretrained(src).eval()
    ids = torch.ones(1, MAX_LEN, dtype=torch.long)
    fp32 = ARTIFACTS / "model_fp32.onnx"
    torch.onnx.export(model, (ids, torch.ones_like(ids)), fp32, input_names=["input_ids", "attention_mask"],
                      output_names=["logits"], dynamic_axes={"input_ids": {0: "b", 1: "t"}, "attention_mask": {0: "b", 1: "t"},
                                                             "logits": {0: "b"}}, opset_version=17)
    quantize_dynamic(fp32, serve / "model.onnx", weight_type=QuantType.QInt8)
    for f in ("tokenizer.json", "thresholds.json"):
        shutil.copy(src / f, serve / f)


def evaluate(serve=SERVE, save_as="pred_test_onnx.npy"):
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(serve / "tokenizer.json"))
    tok.enable_truncation(MAX_LEN)
    tok.enable_padding(length=MAX_LEN)
    sess = ort.InferenceSession(str(serve / "model.onnx"), providers=["CPUExecutionProvider"])
    test = load("test")
    out = []
    t0 = time.time()
    for i in range(0, len(test), 256):
        enc = tok.encode_batch(list(test["text"].iloc[i:i + 256]))
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
        out.append(1 / (1 + np.exp(-sess.run(None, {"input_ids": ids, "attention_mask": mask})[0])))
    batch_ms = (time.time() - t0) / len(test) * 1000
    p = np.vstack(out)
    np.save(ARTIFACTS / save_as, p)
    lat = []
    tok1 = Tokenizer.from_file(str(serve / "tokenizer.json"))
    tok1.enable_truncation(MAX_LEN)
    for t in test["text"].iloc[:300]:
        s = time.perf_counter()
        e = tok1.encode(t)
        sess.run(None, {"input_ids": np.array([e.ids], dtype=np.int64), "attention_mask": np.array([e.attention_mask], dtype=np.int64)})
        lat.append((time.perf_counter() - s) * 1000)
    return p, batch_ms, lat


def main():
    export()
    thr = json.loads((SERVE / "thresholds.json").read_text())
    p, batch_ms, lat = evaluate()
    y = targets(load("test"))
    bert = json.loads((REPORTS / "bert.json").read_text())
    res = {
        "name": "DistilBERT ONNX int8",
        "test": report(y, p, thr),
        "ci": bootstrap(y, p, thr),
        "predict_ms": batch_ms,
        "latency_ms_p50": float(np.percentile(lat, 50)),
        "latency_ms_p95": float(np.percentile(lat, 95)),
        "size_mb": (SERVE / "model.onnx").stat().st_size / 2**20,
        "fp32_size_mb": (ARTIFACTS / "model_fp32.onnx").stat().st_size / 2**20,
        "train_time_s": bert["train_time_s"],
        "max_abs_diff_vs_torch": float(np.abs(p - np.load(ARTIFACTS / "pred_test_bert.npy")).max()),
    }
    (REPORTS / "onnx.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    model_id = "0x" + sha256(SERVE / "model.onnx")
    card = {
        "name": "toxguard-distilbert-int8",
        "version": "1.0.0",
        "modelId": model_id,
        "file": "model.onnx",
        "base": "distilbert-base-uncased",
        "labels": LABELS,
        "max_len": MAX_LEN,
        "thresholds": thr,
        "contract_threshold_bps": int(round(thr["any"] * 10000)),
        "metrics_test": {k: res["test"]["any"][k] for k in ("roc_auc", "pr_auc", "f1", "precision", "recall", "fpr")},
        "macro_roc_auc": res["test"]["macro_roc_auc"],
        "ci95": res["ci"],
        "trained_at": time.strftime("%Y-%m-%d"),
    }
    ref = np.random.default_rng(0).choice(p.max(axis=1), 5000, replace=False)
    (SERVE / "reference_scores.json").write_text(json.dumps([round(float(v), 4) for v in ref]))
    (SERVE / "model_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    (ARTIFACTS.parent.parent / "docs" / "model_card.md").write_text(write_card_md(card, res), encoding="utf-8")
    print(json.dumps(res, indent=2))
    print("modelId", model_id)


def write_card_md(card, res):
    data = json.loads((REPORTS / "data_log.json").read_text(encoding="utf-8"))
    m = card["metrics_test"]
    ci = card["ci95"]
    rows = "\n".join(f"| {lab} | {res['test'][lab]['roc_auc']:.4f} | {res['test'][lab]['pr_auc']:.4f} | {res['test'][lab]['f1']:.4f} | "
                     f"{res['test'][lab]['threshold']:.3f} |" for lab in LABELS + ["any"])
    md = f"""# Картка моделі {card['name']} {card['version']}

| Поле | Значення |
|---|---|
| modelId (sha256 файлу model.onnx) | `{card['modelId']}` |
| Основа | {card['base']}, дотренована на 6 мітках, ONNX, динамічне квантування int8 |
| Розмір файлу | {res['size_mb']:.1f} МБ (fp32 {res['fp32_size_mb']:.1f} МБ) |
| Затримка на CPU, один текст | p50 {res['latency_ms_p50']:.1f} мс, p95 {res['latency_ms_p95']:.1f} мс |
| Поріг у контракті | {card['contract_threshold_bps']} б.п. (max ймовірність за 6 мітками) |
| Дата навчання | {card['trained_at']} |

## Призначення

Оцінка токсичності англомовних коментарів для платформи ToxGuard. Модель лише приховує допис до розгляду апеляції,
остаточне рішення про спірні дописи ухвалює журі. Не призначена для інших мов, для оцінки людей чи автоматичних банів.

## Дані

Jigsaw Toxic Comment Classification Challenge (Wikipedia Talk, CC BY-SA 3.0). Навчання {data['train_rows']}, валідація
{data['val_rows']} (стратифіковано за міткою any), тест {data['test_rows']} (офіційний розмічений тест Kaggle, не
використовувався до фінальної оцінки). Прибрано {data['duplicate_rows_removed']} дублікатів, {data['conflict_rows']} рядків
із суперечливою розміткою та {data['train_in_test_removed']} текстів train, що повторюються в test.

## Метрики на тесті (модель ONNX int8)

| Мітка | ROC AUC | PR AUC | F1 | Поріг |
|---|---|---|---|---|
{rows}

Для any: precision {m['precision']:.3f}, recall {m['recall']:.3f}, FPR {m['fpr']:.4f}. 95 % бутстреп-інтервали:
PR AUC [{ci['pr_auc'][0]:.4f}; {ci['pr_auc'][1]:.4f}], F1 [{ci['f1'][0]:.4f}; {ci['f1'][1]:.4f}], macro ROC AUC
[{ci['macro_roc_auc'][0]:.4f}; {ci['macro_roc_auc'][1]:.4f}].

## Обмеження

- Тексти довші за {card['max_len']} токенів обрізаються, кінець довгого коментаря модель не бачить.
- Підвищена частка хибних тривог на коментарях зі згадками ідентичності (gay, muslim, black тощо), див. звіт ЛР3.
- Маскування слів (1d10t, $tupid) модель сприймає як ознаку токсичності: у експерименті з дрейфом FPR зріс з 8,5 % до 28,5 %, це відстежує монітор дрейфу.
- Мітки threat та identity_hate рідкісні, їхні метрики найменш стабільні.
"""
    return md


if __name__ == "__main__":
    main()

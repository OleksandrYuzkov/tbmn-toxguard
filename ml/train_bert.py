"""Крок 3б: дотренування DistilBERT на шість міток."""
import json
import math
import random
import time

import numpy as np
import torch
from sklearn.metrics import average_precision_score
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

from ml.config import ARTIFACTS, BERT_NAME, LABELS, MAX_LEN, REPORTS, SEED
from ml.data import load, targets
from ml.metrics import any_score, bootstrap, report, thresholds

DEV = "cuda" if torch.cuda.is_available() else "cpu"
BATCH = 32
LR_GRID = [2e-5, 3e-5, 5e-5]
SEARCH_N = 30_000
EPOCHS = 2


def seed_all(s=SEED):
    random.seed(s)
    np.random.seed(s)
    torch.manual_seed(s)
    torch.cuda.manual_seed_all(s)


def encode(tok, texts):
    enc = tok(list(texts), truncation=True, max_length=MAX_LEN, padding="max_length", return_tensors="pt")
    return enc["input_ids"], enc["attention_mask"]


@torch.no_grad()
def predict(model, ids, mask, bs=256):
    model.eval()
    out = []
    for i in range(0, len(ids), bs):
        with torch.autocast(DEV, dtype=torch.float16):
            logits = model(input_ids=ids[i:i + bs].to(DEV), attention_mask=mask[i:i + bs].to(DEV)).logits
        out.append(torch.sigmoid(logits.float()).cpu())
    return torch.cat(out).numpy()


def train(ids, mask, y, lr, epochs, val=None, evals_per_epoch=1, init=BERT_NAME):
    seed_all()
    model = AutoModelForSequenceClassification.from_pretrained(init, num_labels=len(LABELS),
                                                               problem_type="multi_label_classification").to(DEV)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
    steps = epochs * math.ceil(len(ids) / BATCH)
    sched = get_linear_schedule_with_warmup(opt, int(0.06 * steps), steps)
    scaler = torch.amp.GradScaler()
    yt = torch.tensor(y)
    history, best, best_state = [], -1.0, None
    step = 0
    eval_every = math.ceil(len(ids) / BATCH / evals_per_epoch)
    running = []
    g = torch.Generator().manual_seed(SEED)
    for ep in range(epochs):
        perm = torch.randperm(len(ids), generator=g)
        model.train()
        for i in range(0, len(ids), BATCH):
            b = perm[i:i + BATCH]
            with torch.autocast(DEV, dtype=torch.float16):
                out = model(input_ids=ids[b].to(DEV), attention_mask=mask[b].to(DEV), labels=yt[b].to(DEV))
            opt.zero_grad(set_to_none=True)
            scaler.scale(out.loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            running.append(out.loss.item())
            step += 1
            if val is not None and (step % eval_every == 0 or step == steps):
                pv = predict(model, val[0], val[1])
                vy = val[2]
                vloss = float(torch.nn.functional.binary_cross_entropy(torch.tensor(pv).clamp(1e-7, 1 - 1e-7), torch.tensor(vy)))
                ap = average_precision_score(vy.max(axis=1), any_score(pv))
                history.append({"epoch": step / (steps / epochs), "train_loss": float(np.mean(running)), "val_loss": vloss, "val_pr_auc": float(ap)})
                print(history[-1], flush=True)
                running = []
                if ap > best:
                    best = ap
                    best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
                model.train()
    if best_state is not None:
        model.load_state_dict(best_state)
    return model, history


def main():
    seed_all()
    tok = AutoTokenizer.from_pretrained(BERT_NAME)
    train_df, val_df, test_df = load("train"), load("val"), load("test")
    t0 = time.time()
    tr_ids, tr_mask = encode(tok, train_df["text"])
    va_ids, va_mask = encode(tok, val_df["text"])
    te_ids, te_mask = encode(tok, test_df["text"])
    lens = (tr_mask.sum(1) >= MAX_LEN).float().mean().item()
    print(f"токенізація {time.time() - t0:.0f} с, обрізано до {MAX_LEN} токенів: {lens:.3%}", flush=True)
    ytr, yva, yte = targets(train_df), targets(val_df), targets(test_df)
    val = (va_ids, va_mask, yva)

    rng = np.random.default_rng(SEED)
    sub = torch.tensor(rng.choice(len(tr_ids), SEARCH_N, replace=False))
    search = []
    for lr in LR_GRID:
        t0 = time.time()
        m, _ = train(tr_ids[sub], tr_mask[sub], ytr[sub.numpy()], lr, 1)
        pv = predict(m, va_ids, va_mask)
        search.append({"lr": lr, "val_pr_auc": float(average_precision_score(yva.max(axis=1), any_score(pv))),
                       "time_s": time.time() - t0})
        print(search[-1], flush=True)
        del m
        torch.cuda.empty_cache()
    best_lr = max(search, key=lambda r: r["val_pr_auc"])["lr"]

    t0 = time.time()
    model, history = train(tr_ids, tr_mask, ytr, best_lr, EPOCHS, val=val, evals_per_epoch=4)
    train_time = time.time() - t0
    p_val = predict(model, va_ids, va_mask)
    thr = thresholds(yva, p_val)
    t0 = time.time()
    p_test = predict(model, te_ids, te_mask)
    per_item = (time.time() - t0) / len(te_ids)
    np.save(ARTIFACTS / "pred_val_bert.npy", p_val)
    np.save(ARTIFACTS / "pred_test_bert.npy", p_test)
    out = ARTIFACTS / "bert"
    model.save_pretrained(out)
    tok.save_pretrained(out)
    (out / "thresholds.json").write_text(json.dumps(thr, indent=2))
    size = sum(f.stat().st_size for f in out.glob("*")) / 2**20
    res = {
        "name": "DistilBERT",
        "best_params": {"lr": best_lr, "epochs": EPOCHS, "batch": BATCH, "max_len": MAX_LEN},
        "grid": search,
        "learning_curve": history,
        "test": report(yte, p_test, thr),
        "ci": bootstrap(yte, p_test, thr),
        "train_time_s": train_time,
        "predict_ms": per_item * 1000,
        "predict_device": torch.cuda.get_device_name(0) if DEV == "cuda" else "cpu",
        "size_mb": size,
        "truncated_share": lens,
    }
    (REPORTS / "bert.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print("test any", res["test"]["any"], "macro ROC", res["test"]["macro_roc_auc"], "CI", res["ci"])


if __name__ == "__main__":
    main()

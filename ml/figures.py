"""Графіки ЛР3 з результатів навчання."""
import json
import re

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.metrics import average_precision_score, confusion_matrix, precision_recall_curve, roc_curve

from ml.config import ARTIFACTS, FIGURES, LABELS, REPORTS
from ml.data import load, targets

plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 150})
NAMES = {"lr": "TF-IDF + LR", "lgbm": "LightGBM", "bert": "DistilBERT"}
COLORS = {"lr": "#8c8c8c", "lgbm": "#2a9d8f", "bert": "#3b5bdb"}
IDENTITY = ["gay", "lesbian", "homosexual", "muslim", "islam", "jew", "jewish", "black", "white", "women", "woman",
            "christian", "transgender", "mexican", "african", "asian"]


def res(k):
    return json.loads((REPORTS / f"{k}.json").read_text())


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIGURES / name, bbox_inches="tight")
    plt.close(fig)


def learning(r):
    fig, ax = plt.subplots(1, 3, figsize=(14, 4))
    lc = r["lr"]["learning_curve"]
    n = [x["n"] for x in lc]
    ax[0].plot(n, [x["train_pr_auc"] for x in lc], "o-", color="#8c8c8c", label="train")
    ax[0].plot(n, [x["val_pr_auc"] for x in lc], "o-", color="#3b5bdb", label="val")
    ax[0].set_xscale("log")
    ax[0].set_xlabel("розмір навчальної вибірки")
    ax[0].set_ylabel("PR AUC (any)")
    ax[0].set_title("TF-IDF + LR: крива навчання")
    ax[0].legend(frameon=False)
    h = r["bert"]["learning_curve"]
    ep = [x["epoch"] for x in h]
    ax[1].plot(ep, [x["train_loss"] for x in h], "o-", color="#8c8c8c", label="train")
    ax[1].plot(ep, [x["val_loss"] for x in h], "o-", color="#e8590c", label="val")
    ax[1].set_xlabel("епоха")
    ax[1].set_ylabel("BCE")
    ax[1].set_title("DistilBERT: втрати")
    ax[1].legend(frameon=False)
    best = max(h, key=lambda x: x["val_pr_auc"])
    ax[2].plot(ep, [x["val_pr_auc"] for x in h], "s-", color="#3b5bdb")
    ax[2].plot([best["epoch"]], [best["val_pr_auc"]], "o", ms=11, mfc="none", mec="#b42318", mew=2)
    ax[2].annotate(f"збережено, {best['val_pr_auc']:.4f}", (best["epoch"], best["val_pr_auc"]), xytext=(-70, -75),
                   textcoords="offset points", arrowprops={"arrowstyle": "->"})
    ax[2].set_xlabel("епоха")
    ax[2].set_ylabel("PR AUC (any), val")
    ax[2].set_title("DistilBERT: метрика на валідації")
    for a in ax:
        a.grid(axis="y", alpha=0.3)
    save(fig, "01_learning_curves.png")


def roc_pr(y, preds):
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.5))
    ya = y.max(axis=1)
    for k, p in preds.items():
        pa = p.max(axis=1)
        f, t, _ = roc_curve(ya, pa)
        ax[0].plot(f, t, color=COLORS[k], label=NAMES[k])
        pr, rc, _ = precision_recall_curve(ya, pa)
        ax[1].plot(rc, pr, color=COLORS[k], label=f"{NAMES[k]} (AP {average_precision_score(ya, pa):.3f})")
    ax[0].set_xscale("log")
    ax[0].set_xlim(1e-3, 1)
    ax[0].set_xlabel("FPR (лог. шкала)")
    ax[0].set_ylabel("TPR")
    ax[0].set_title("ROC, мітка any")
    ax[0].legend()
    ax[1].axhline(ya.mean(), ls=":", color="#bbb", label=f"випадкова ({ya.mean():.3f})")
    ax[1].set_xlabel("recall")
    ax[1].set_ylabel("precision")
    ax[1].set_title("Precision-Recall, мітка any")
    ax[1].legend(loc="lower left")
    save(fig, "03_roc_pr.png")


def confusion(y, p, thr):
    ya = y.max(axis=1)
    pred = (p.max(axis=1) >= thr["any"]).astype(int)
    cm = confusion_matrix(ya, pred)
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.3), gridspec_kw={"width_ratios": [1, 1.5]})
    ax[0].imshow(cm / cm.sum(axis=1, keepdims=True), cmap="Blues", vmin=0, vmax=1)
    for i in range(2):
        for j in range(2):
            ax[0].text(j, i, f"{cm[i, j]}\n({cm[i, j] / cm[i].sum():.1%})", ha="center", va="center",
                       color="white" if cm[i, j] / cm[i].sum() > 0.5 else "black")
    ax[0].set_xticks([0, 1], ["норм.", "токсичний"])
    ax[0].set_yticks([0, 1], ["норм.", "токсичний"])
    ax[0].set_xlabel("прогноз")
    ax[0].set_ylabel("факт")
    ax[0].set_title(f"DistilBERT, any, поріг {thr['any']:.2f}")
    rec, prec = [], []
    for i, lab in enumerate(LABELS):
        pr = (p[:, i] >= thr[lab]).astype(int)
        tp = (pr & (y[:, i] == 1)).sum()
        rec.append(tp / max(y[:, i].sum(), 1))
        prec.append(tp / max(pr.sum(), 1))
    x = np.arange(len(LABELS))
    ax[1].bar(x - 0.2, prec, 0.4, color="#3b5bdb", label="precision")
    ax[1].bar(x + 0.2, rec, 0.4, color="#e8590c", label="recall")
    ax[1].set_xticks(x, LABELS, rotation=20)
    ax[1].set_ylim(0, 1.12)
    ax[1].set_title("Precision і recall за мітками")
    ax[1].legend(loc="upper right", ncol=2, frameon=False)
    save(fig, "02_confusion.png")
    return cm


def importance(r):
    lr = __import__("joblib").load(ARTIFACTS / "lr.joblib")
    vocab = np.array(lr["vectorizer"].get_feature_names_out())
    coef = lr["models"][0].coef_[0]
    top = np.argsort(-coef)[:15]
    gb = __import__("joblib").load(ARTIFACTS / "lgbm.joblib")
    names = np.array(list(gb["vectorizer"].get_feature_names_out()) + __import__("ml.text", fromlist=["x"]).FEATURE_NAMES)
    share = np.mean([g / g.sum() for g in (m.booster_.feature_importance("gain") for m in gb["models"])], axis=0)
    order = np.argsort(-share)[:15]
    imp = [{"feature": names[i], "gain": float(share[i])} for i in order]
    fig, ax = plt.subplots(1, 2, figsize=(11, 5))
    ax[0].barh(vocab[top][::-1], coef[top][::-1], color="#8c8c8c")
    ax[0].set_title("LR, мітка toxic: найбільші коефіцієнти")
    ax[1].barh([d["feature"] for d in imp][::-1], [d["gain"] for d in imp][::-1], color="#2a9d8f")
    ax[1].set_title("LightGBM: частка gain, середнє за 6 мітками")
    ax[1].set_xlabel("частка сумарного gain моделі")
    save(fig, "04_importance.png")
    eng = {n: float(share[len(names) - len(r["lgbm"]["engineered_importance"]) + k]) for k, n in enumerate(r["lgbm"]["engineered_importance"])}
    return {"lr_top": vocab[top].tolist(), "lgbm_top": imp, "lgbm_engineered_share": eng}


def comparison(r):
    keys = ["lr", "lgbm", "bert"]
    metrics = [("pr_auc", "PR AUC (any)"), ("f1", "F1 (any)"), ("macro_roc_auc", "macro ROC AUC")]
    fig, ax = plt.subplots(figsize=(10, 4.3))
    x = np.arange(len(metrics))
    for i, k in enumerate(keys):
        vals = [r[k]["test"]["any"]["pr_auc"], r[k]["test"]["any"]["f1"], r[k]["test"]["macro_roc_auc"]]
        ci = r[k]["ci"]
        lo = [vals[0] - ci["pr_auc"][0], vals[1] - ci["f1"][0], vals[2] - ci["macro_roc_auc"][0]]
        hi = [ci["pr_auc"][1] - vals[0], ci["f1"][1] - vals[1], ci["macro_roc_auc"][1] - vals[2]]
        b = ax.bar(x + (i - 1) * 0.27, vals, 0.25, yerr=[lo, hi], capsize=4, color=COLORS[k], label=NAMES[k])
        for rect, v, h in zip(b, vals, hi):
            ax.text(rect.get_x() + rect.get_width() / 2, v + h + 0.012, f"{v:.3f}", ha="center", fontsize=9)
    ax.set_xticks(x, [m[1] for m in metrics])
    ax.set_ylim(0, 1.18)
    ax.set_title("Порівняння моделей на тесті (95 % бутстреп-інтервали)")
    ax.legend(loc="upper left", ncol=3, frameon=False)
    save(fig, "05_comparison.png")


def hyper(r):
    fig, ax = plt.subplots(1, 3, figsize=(13, 4))
    g = r["lr"]["grid"]
    ax[0].errorbar([x["C"] for x in g], [x["pr_auc_mean"] for x in g], yerr=[x["pr_auc_std"] for x in g], fmt="o-",
                   capsize=4, color="#8c8c8c")
    ax[0].set_xscale("log")
    ax[0].set_xlabel("C (обернена сила регуляризації)")
    ax[0].set_ylabel("PR AUC, 5 фолдів")
    ax[0].set_title("LR: вплив C")
    t = r["lgbm"]["grid"]
    sc = ax[1].scatter([x["num_leaves"] for x in t], [x["val_pr_auc"] for x in t], c=[x["colsample_bytree"] for x in t],
                       cmap="viridis", s=50)
    plt.colorbar(sc, ax=ax[1], label="colsample_bytree")
    ax[1].set_xscale("log")
    ax[1].set_xlabel("num_leaves")
    ax[1].set_ylabel("PR AUC, val")
    ax[1].set_title(f"LightGBM: {len(t)} спроб Optuna")
    bad = min(t, key=lambda x: x["val_pr_auc"])
    if bad["best_iter"] < 20:
        ax[1].annotate(f"зупинка на {bad['best_iter']}-й ітерації", (bad["num_leaves"], bad["val_pr_auc"]), xytext=(15, 20),
                       textcoords="offset points", fontsize=9, arrowprops={"arrowstyle": "->"})
    b = r["bert"]["grid"]
    ax[2].plot([x["lr"] for x in b], [x["val_pr_auc"] for x in b], "o-", color="#3b5bdb")
    ax[2].set_xlabel("learning rate")
    ax[2].set_ylabel("PR AUC, val")
    ax[2].set_title("DistilBERT: вплив lr (30 тис., 1 епоха)")
    save(fig, "06_hyperparams.png")


def errors(test, y, p, thr):
    ya = y.max(axis=1)
    pa = p.max(axis=1)
    pred = pa >= thr["any"]
    text = test["text"].str.lower()
    rows = []
    base_fpr = (pred & (ya == 0)).sum() / (ya == 0).sum()
    base_fnr = (~pred & (ya == 1)).sum() / (ya == 1).sum()
    for w in IDENTITY:
        m = text.str.contains(rf"\b{w}\b", regex=True).to_numpy()
        neg = m & (ya == 0)
        pos = m & (ya == 1)
        if neg.sum() >= 30 and pos.sum() >= 10:
            rows.append({"term": w, "n": int(m.sum()), "fpr": float((pred & neg).sum() / neg.sum()),
                         "fnr": float((~pred & pos).sum() / pos.sum())})
    rows.sort(key=lambda r: -r["fpr"])
    fig, ax = plt.subplots(figsize=(10, 4.5))
    x = np.arange(len(rows))
    ax.bar(x, [r["fpr"] for r in rows], color="#e8590c", label="FPR (хибні тривоги)")
    ax.axhline(base_fpr, color="#333", ls="--", label=f"FPR загалом {base_fpr:.3f}")
    ax.set_xticks(x, [f"{r['term']} ({r['n']})" for r in rows], fontsize=9, rotation=35, ha="right")
    ax.set_ylabel("частка нормальних, прихованих моделлю")
    ax.set_title("Аналіз помилок 1: хибні тривоги на коментарях зі згадками ідентичності")
    ax.legend()
    save(fig, "07_errors_identity.png")

    words = test["text"].str.split().str.len().to_numpy()
    edges = [0, 5, 10, 20, 40, 80, 160, 10_000]
    lab = ["<5", "5-9", "10-19", "20-39", "40-79", "80-159", "160+"]
    fpr, fnr, n = [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (words >= a) & (words < b)
        fpr.append((pred & m & (ya == 0)).sum() / max((m & (ya == 0)).sum(), 1))
        fnr.append((~pred & m & (ya == 1)).sum() / max((m & (ya == 1)).sum(), 1))
        n.append(int(m.sum()))
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.3))
    xx = np.arange(len(lab))
    ax[0].bar(xx - 0.2, fpr, 0.4, color="#e8590c", label="FPR")
    ax[0].bar(xx + 0.2, fnr, 0.4, color="#3b5bdb", label="FNR (пропуски)")
    ax[0].set_xticks(xx, lab)
    ax[0].set_xlabel("довжина коментаря, слів (128 токенів ≈ 90 слів)")
    ax[0].set_title("Аналіз помилок 2: помилки за довжиною")
    ax[0].legend()
    ax[1].hist(pa[(ya == 0)], bins=50, alpha=0.6, color="#2a9d8f", label="нормальні", log=True)
    ax[1].hist(pa[(ya == 1)], bins=50, alpha=0.6, color="#e8590c", label="токсичні", log=True)
    ax[1].axvline(thr["any"], color="#333", ls="--", label=f"поріг {thr['any']:.2f}")
    ax[1].set_xlabel("оцінка моделі (max за мітками)")
    ax[1].set_title("Розподіл оцінок за класами (лог. шкала)")
    ax[1].legend()
    save(fig, "08_errors_length.png")

    fp_idx = np.where(pred & (ya == 0))[0]
    fn_idx = np.where(~pred & (ya == 1))[0]
    fp = fp_idx[np.argsort(-pa[fp_idx])][:8]
    fn = fn_idx[np.argsort(pa[fn_idx])][:8]
    ex = {"fp": [{"text": test["text"].iloc[i][:160], "score": float(pa[i])} for i in fp],
          "fn": [{"text": test["text"].iloc[i][:160], "score": float(pa[i]), "labels": [LABELS[j] for j in range(6) if y[i, j]]} for i in fn]}
    return {"identity": rows, "base_fpr": float(base_fpr), "base_fnr": float(base_fnr),
            "length": {"labels": lab, "fpr": [float(v) for v in fpr], "fnr": [float(v) for v in fnr], "n": n}, "examples": ex}


def per_label(r):
    fig, ax = plt.subplots(figsize=(11, 4))
    x = np.arange(len(LABELS))
    for i, k in enumerate(["lr", "lgbm", "bert"]):
        ax.bar(x + (i - 1) * 0.27, [r[k]["test"][l]["pr_auc"] for l in LABELS], 0.25, color=COLORS[k], label=NAMES[k])
    ax.set_xticks(x, LABELS)
    ax.set_ylabel("PR AUC")
    ax.set_ylim(0, 1)
    ax.set_title("PR AUC за мітками на тесті")
    ax.legend(loc="upper right", ncol=3, frameon=False)
    save(fig, "09_per_label.png")


def main():
    r = {k: res(k) for k in ("lr", "lgbm", "bert")}
    test = load("test")
    y = targets(test)
    preds = {k: np.load(ARTIFACTS / f"pred_test_{k}.npy") for k in ("lr", "lgbm", "bert")}
    thr = r["bert"]["test"]
    thr = {l: thr[l]["threshold"] for l in LABELS + ["any"]}
    learning(r)
    roc_pr(y, preds)
    cm = confusion(y, preds["bert"], thr)
    imp = importance(r)
    comparison(r)
    hyper(r)
    err = errors(test, y, preds["bert"], thr)
    per_label(r)
    err["confusion"] = cm.tolist()
    err["importance"] = imp
    (REPORTS / "analysis.json").write_text(json.dumps(err, indent=2, ensure_ascii=False), encoding="utf-8")
    print("графіки:", sorted(p.name for p in FIGURES.glob("*.png")))


if __name__ == "__main__":
    main()

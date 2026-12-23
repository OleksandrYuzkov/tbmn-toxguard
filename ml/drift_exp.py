"""Експеримент з дрейфом: користувачі починають маскувати образи (1d10t, $tupid)."""
import json

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from api.app.drift import ALERT, WARN, psi
from ml.config import ARTIFACTS, FIGURES, REPORTS, SEED
from ml.data import load, targets
from ml.text import obfuscate
from ml.service.app import probs

WINDOW = 200
STEP = 50


def scores(texts):
    return np.concatenate([probs(texts[i:i + 64]).max(axis=1) for i in range(0, len(texts), 64)])


def plot(out):
    rows, half, alert_at = out["rows"], out["half"], out["alert_at"]
    fig, (ax, a2) = plt.subplots(2, 1, figsize=(11, 6.2), sharex=True, gridspec_kw={"height_ratios": [3, 2]})
    e = [r["end"] for r in rows]
    ax.plot(e, [r["psi"] for r in rows], "o-", color="#e8590c", lw=2, ms=4, label="PSI оцінок (вікно 200)")
    ax.axhline(WARN, ls=":", color="#b54708", label=f"попередження {WARN}")
    ax.axhline(ALERT, ls="--", color="#b42318", label=f"тривога {ALERT}")
    for a in (ax, a2):
        a.axvline(half, color="#555", lw=1)
        a.spines[["top", "right"]].set_visible(False)
        a.grid(axis="y", alpha=0.3)
    ax.text(half + 20, max(r["psi"] for r in rows) * 0.92, "початок маскування", fontsize=9)
    if alert_at:
        ax.annotate("сповіщення", (alert_at, rows[e.index(alert_at)]["psi"]), xytext=(alert_at + 250, ALERT * 2.2),
                    arrowprops={"arrowstyle": "->"})
    ax.set_ylabel("PSI")
    ax.legend(loc="upper left", fontsize=9, frameon=False)
    ax.set_title("Дрейф: маскування образ у другій половині потоку")
    a2.plot(e, [r["recall"] for r in rows], "s-", color="#3b5bdb", lw=2, ms=4, label="recall")
    a2.plot(e, [r["fpr"] for r in rows], "^-", color="#b42318", lw=2, ms=4, label="FPR")
    a2.set_ylim(0, 1.02)
    a2.set_ylabel("частка у вікні")
    a2.legend(loc="center left", fontsize=9, frameon=False)
    a2.set_xlabel("кількість коментарів у потоці")
    fig.tight_layout()
    fig.savefig(FIGURES / "10_drift.png", bbox_inches="tight", dpi=150)


def main():
    rng = np.random.default_rng(SEED)
    test = load("test")
    y = targets(test).max(axis=1)
    thr = json.loads((ARTIFACTS / "serve" / "thresholds.json").read_text())["any"]
    ref = np.array(json.loads((ARTIFACTS / "serve" / "reference_scores.json").read_text()))
    tox = np.where(y == 1)[0]
    norm = np.where(y == 0)[0]
    idx = np.concatenate([rng.choice(norm, 2400, replace=False), rng.choice(tox, 600, replace=False)])
    rng.shuffle(idx)
    texts = test["text"].iloc[idx].tolist()
    labels = y[idx]
    half = len(texts) // 2
    drifted = texts[:half] + [obfuscate(t, rng) for t in texts[half:]]
    s = scores(drifted)
    rows = []
    alert_at = None
    for end in range(WINDOW, len(s) + 1, STEP):
        w = slice(end - WINDOW, end)
        v = psi(ref, s[w])
        tp = ((s[w] >= thr) & (labels[w] == 1)).sum()
        rec = tp / max((labels[w] == 1).sum(), 1)
        fpr = ((s[w] >= thr) & (labels[w] == 0)).sum() / max((labels[w] == 0).sum(), 1)
        rows.append({"end": end, "psi": float(v), "recall": float(rec), "fpr": float(fpr)})
        if v >= ALERT and alert_at is None:
            alert_at = end
    before = [r for r in rows if r["end"] <= half]
    after = [r for r in rows if r["end"] - WINDOW >= half]
    out = {"window": WINDOW, "alert_at": alert_at, "half": half,
           "psi_before": float(np.mean([r["psi"] for r in before])), "psi_after": float(np.mean([r["psi"] for r in after])),
           "recall_before": float(np.mean([r["recall"] for r in before])), "recall_after": float(np.mean([r["recall"] for r in after])),
           "fpr_before": float(np.mean([r["fpr"] for r in before])), "fpr_after": float(np.mean([r["fpr"] for r in after])),
           "rows": rows}
    (REPORTS / "drift.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    plot(out)
    print({k: v for k, v in out.items() if k != "rows"})


if __name__ == "__main__":
    main()

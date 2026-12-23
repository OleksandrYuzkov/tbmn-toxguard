"""Виявлення дрейфу: PSI розподілу оцінок моделі."""
import numpy as np

BINS = np.array([0, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9, 1.0001])
ALERT = 0.2
WARN = 0.1


def hist(scores):
    h, _ = np.histogram(np.clip(scores, 0, 1), BINS)
    return (h + 0.5) / (h.sum() + 0.5 * len(h))


def psi(ref, cur):
    r, c = hist(ref), hist(cur)
    return float(np.sum((c - r) * np.log(c / r)))


def level(v):
    return "alert" if v >= ALERT else "warn" if v >= WARN else "ok"


def drift_report(reference, scores, window=50):
    ref = np.asarray(reference, dtype=float)
    scores = np.asarray(scores, dtype=float)
    series = []
    for end in range(window, len(scores) + 1, max(window // 5, 1)):
        v = psi(ref, scores[end - window:end])
        series.append({"end": end, "psi": round(v, 4), "level": level(v)})
    cur = psi(ref, scores[-window:]) if len(scores) >= 10 else None
    return {
        "n": int(len(scores)),
        "window": window,
        "psi": None if cur is None else round(cur, 4),
        "level": "insufficient" if cur is None else level(cur),
        "thresholds": {"warn": WARN, "alert": ALERT},
        "bins": BINS.tolist(),
        "reference": hist(ref).round(4).tolist(),
        "current": None if cur is None else hist(scores[-window:]).round(4).tolist(),
        "series": series,
    }

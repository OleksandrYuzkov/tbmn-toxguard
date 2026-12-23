"""Спільне для експериментів ЛР4: збереження сирих результатів і статистика повторів."""
import json
import platform
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "experiments" / "results"
FIGS = ROOT / "experiments" / "figures"


def save(name, data):
    RESULTS.mkdir(parents=True, exist_ok=True)
    data = {"experiment": name, "finished": time.strftime("%Y-%m-%d %H:%M:%S"), "cpu": platform.processor(), **data}
    (RESULTS / f"{name}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print("збережено", RESULTS / f"{name}.json")


def load(name):
    return json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))


def stats(values):
    """Середнє, стандартне відхилення, медіана, p95 і 95 % інтервал для середнього (t-розподіл)."""
    from scipy import stats as st
    v = np.asarray(values, dtype=float)
    n = len(v)
    sd = float(v.std(ddof=1)) if n > 1 else 0.0
    half = float(st.t.ppf(0.975, n - 1) * sd / np.sqrt(n)) if n > 1 else 0.0
    return {"n": n, "mean": float(v.mean()), "std": sd, "median": float(np.median(v)), "p95": float(np.percentile(v, 95)),
            "min": float(v.min()), "max": float(v.max()), "ci95": [float(v.mean() - half), float(v.mean() + half)]}


GAME_DIRS = ("steamapps\\common", "epic games", "riot games")


def game_running():
    import psutil
    for p in psutil.process_iter(["exe"]):
        exe = (p.info["exe"] or "").lower()
        if any(d in exe for d in GAME_DIRS):
            return True
    return False


def wait_quiet():
    """Вимірювання часу не запускаються, поки на комп'ютері відкрита гра: вона забирає CPU і GPU і псує числа."""
    said = False
    while game_running():
        if not said:
            print("відкрита гра, чекаю", flush=True)
            said = True
        time.sleep(20)


def repeat(fn, n, label=""):
    """n повторів fn(); повтор, під час якого запустили гру, відкидається і виконується знову."""
    out = []
    while len(out) < n:
        wait_quiet()
        r = fn(len(out))
        if game_running():
            print(label, "повтор відкинуто: під час нього запустили гру", flush=True)
            continue
        out.append(r)
    return out

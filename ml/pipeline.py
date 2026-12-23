"""Увесь ML-конвеєр однією командою: python -m ml.pipeline [кроки, які пропустити]"""
import importlib
import sys
import time

STEPS = [("data", "ml.data", "build"), ("lr", "ml.train_lr", "main"), ("lgbm", "ml.train_lgbm", "main"),
         ("bert", "ml.train_bert", "main"), ("export", "ml.export", "main"), ("figures", "ml.figures", "main"),
         ("drift", "ml.drift_exp", "main")]

if __name__ == "__main__":
    skip = set(sys.argv[1:])
    for name, mod, fn in STEPS:
        if name in skip:
            continue
        t = time.time()
        print(f"== {name}", flush=True)
        getattr(importlib.import_module(mod), fn)()
        print(f"== {name}: {time.time() - t:.0f} с", flush=True)

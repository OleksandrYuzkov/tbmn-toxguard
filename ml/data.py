"""Крок 1: очищення, дублікати і розбиття без витоку."""
import json

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split

from ml.config import LABELS, PROCESSED, RAW, REPORTS, SEED, VAL_SIZE
from ml.text import clean, dedup_key


def build():
    tr = pd.read_csv(RAW / "train.csv")
    te = pd.read_csv(RAW / "test.csv").merge(pd.read_csv(RAW / "test_labels.csv"), on="id")
    te = te[te["toxic"] != -1].reset_index(drop=True)
    log = {"train_raw": len(tr), "test_scored": len(te)}

    tr["key"] = tr["comment_text"].map(dedup_key)
    te["key"] = te["comment_text"].map(dedup_key)
    tr = tr[tr["key"] != ""]
    conflict = tr.groupby("key")[LABELS].nunique().max(axis=1) > 1
    bad = set(conflict[conflict].index)
    log["conflict_keys"] = len(bad)
    log["conflict_rows"] = int(tr["key"].isin(bad).sum())
    tr = tr[~tr["key"].isin(bad)]
    before = len(tr)
    tr = tr.drop_duplicates("key")
    log["duplicate_rows_removed"] = before - len(tr)
    overlap = tr["key"].isin(set(te["key"]))
    log["train_in_test_removed"] = int(overlap.sum())
    tr = tr[~overlap].reset_index(drop=True)

    for df in (tr, te):
        df["text"] = df["comment_text"].map(clean)
        df["any"] = (df[LABELS].sum(axis=1) > 0).astype(int)

    train, val = train_test_split(tr, test_size=VAL_SIZE, stratify=tr["any"], random_state=SEED)
    cols = ["id", "text"] + LABELS + ["any"]
    for name, df in (("train", train), ("val", val), ("test", te)):
        df[cols].reset_index(drop=True).to_parquet(PROCESSED / f"{name}.parquet", index=False)
        log[f"{name}_rows"] = len(df)
        log[f"{name}_any_share"] = round(float(df["any"].mean()), 4)
    assert not set(train["key"]) & set(val["key"]), "дублікат між train і val"
    assert not set(train["key"]) & set(te["key"]), "дублікат між train і test"
    log["leak_check"] = "train/val/test не мають спільних текстів після нормалізації"
    (REPORTS / "data_log.json").write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
    return log


def load(name):
    return pd.read_parquet(PROCESSED / f"{name}.parquet")


def targets(df):
    return df[LABELS].to_numpy(dtype=np.float32)


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, ensure_ascii=False))

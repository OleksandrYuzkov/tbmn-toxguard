"""Наповнення локального стенда: дописи з тестової вибірки, один допис з підміненим текстом, потік з маскуванням (--masked)."""
import os
import sqlite3
import sys
import time

import httpx
import numpy as np
import pandas as pd

from common.chain import Chain
from ml.text import obfuscate

API = os.getenv("API_URL", "http://127.0.0.1:8000")
RPC = os.getenv("RPC_URL", "http://127.0.0.1:8545")
DEPLOYMENT = os.getenv("DEPLOYMENT_FILE", "contracts/deployments/localhost.json")
DB = os.getenv("E2E_DB", "tests/.e2e.db")


def publish(chain, author, text, tamper=None):
    rec = httpx.post(f"{API}/api/posts", json={"text": text, "author": author}).raise_for_status().json()
    if tamper:
        con = sqlite3.connect(DB)
        con.execute("UPDATE posts SET text = ? WHERE id = ?", (tamper, rec["id"]))
        con.commit()
        con.close()
    h = chain.registry.functions.createPost(rec["contentHash"], rec["ref"]).transact({"from": author})
    rc = chain.w3.eth.wait_for_transaction_receipt(h)
    ev = chain.registry.events.PostCreated().process_receipt(rc)[0]
    post_id = ev["args"]["postId"]
    httpx.post(f"{API}/api/posts/{rec['id']}/link", json={"postId": post_id, "txHash": rc.transactionHash.to_0x_hex()})
    return post_id, rc.transactionHash.to_0x_hex()


def main(n=60):
    chain = Chain(RPC, DEPLOYMENT)
    accs = chain.w3.eth.accounts
    test = pd.read_parquet("data/processed/test.parquet")
    sample = test[test["text"].str.len().between(20, 600)].sample(n, random_state=7)
    for i, text in enumerate(sample["text"]):
        pid, h = publish(chain, accs[6 + i % 2], text)
        print(pid, h, flush=True)
        time.sleep(0.2)
    original = "Please add a source for the population figure in the infobox."
    pid, h = publish(chain, accs[6], original, tamper="Please add a source for the population figure in the infobox, you moron.")
    print("підмінений", pid, h)


def masked(n=80):
    chain = Chain(RPC, DEPLOYMENT)
    accs = chain.w3.eth.accounts
    test = pd.read_parquet("data/processed/test.parquet")
    pool = test[test["text"].str.len().between(20, 600)]
    sample = pd.concat([pool[pool["any"] == 0].sample(int(n * 0.9), random_state=11), pool[pool["any"] == 1].sample(n - int(n * 0.9), random_state=11)])
    rng = np.random.default_rng(11)
    for i, text in enumerate(sample.sample(frac=1, random_state=11)["text"]):
        pid, h = publish(chain, accs[8 + i % 2], obfuscate(text, rng))
        print(pid, h, flush=True)
        time.sleep(0.2)


if __name__ == "__main__":
    if "--masked" in sys.argv:
        masked()
    else:
        main(int(sys.argv[1]) if len(sys.argv) > 1 else 60)

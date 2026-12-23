"""ЛР4, додаткове завдання: дві версії моделі, зареєстровані в ланцюгу, на однакових даних.

Ті самі 120 коментарів тесту (30 токсичних і 30 нетоксичних, кожен у звичайному і замаскованому вигляді)
публікуються двічі: перший раз рішення ухвалює версія 1.0.0, другий раз 1.1.0. Статистику кожної версії
рахуємо лише з подій ланцюга (DecisionRecorded і modelStats), як це зробив би незалежний аудитор.

python -m experiments.versions_exp publish v1   # оракул з версією 1.0.0
python -m experiments.versions_exp publish v2   # після заміни ML-сервісу і реєстрації 1.1.0
python -m experiments.versions_exp report
"""
import json
import sys

import httpx
import numpy as np

from ml.config import SEED
from ml.data import load
from ml.text import obfuscate
from experiments.chain_exp import Decisions, chain, fresh_accounts, publish
from experiments.common import RESULTS, save

STATE = RESULTS / "versions_posts.json"


def texts():
    test = load("test")
    test = test[test["text"].str.len().between(30, 400)]
    rng = np.random.default_rng(SEED)
    tox = test[test["any"] == 1].sample(30, random_state=SEED)
    ok = test[test["any"] == 0].sample(30, random_state=SEED)
    rows = []
    for df, y in ((tox, 1), (ok, 0)):
        for t in df["text"]:
            rows.append({"text": t, "toxic": y, "masked": False})
            rows.append({"text": obfuscate(t, rng, 0.9), "toxic": y, "masked": True})
    return rows


def run_publish(tag):
    c = chain()
    http = httpx.Client(timeout=60)
    dec = Decisions(c)
    authors = fresh_accounts(c, 10)
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    rows = texts()
    out = []
    for i, r in enumerate(rows):
        pid, _ = publish(c, http, authors[i % 10], r["text"])
        out.append({**r, "postId": pid})
    for r in out:
        seen = dec.wait(r["postId"], 120)
        r["scoreBps"] = seen[1] if seen else None
    state[tag] = out
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    print(tag, "опубліковано", len(out), "рішень", sum(r["scoreBps"] is not None for r in out))


def report():
    c = chain()
    state = json.loads(STATE.read_text(encoding="utf-8"))
    events = {ev["args"]["postId"]: ev for ev in c.engine.events.DecisionRecorded.get_logs(from_block=0)}
    out = {"n_per_version": len(state["v1"]), "versions": {}}
    for tag, rows in state.items():
        model_ids = {"0x" + events[r["postId"]]["args"]["modelId"].hex() for r in rows}
        assert len(model_ids) == 1, model_ids
        mid = model_ids.pop()
        decisions, hidden, overturned = c.engine.functions.modelStats(mid).call()
        res = {"modelId": mid, "chain_stats": {"decisions": decisions, "hidden": hidden, "overturned": overturned}}
        for part, sel in (("clean", False), ("masked", True)):
            sub = [r for r in rows if r["masked"] == sel]
            toxic = [events[r["postId"]]["args"]["toxic"] for r in sub]
            y = [r["toxic"] for r in sub]
            tp = sum(t and yy for t, yy in zip(toxic, y))
            fp = sum(t and not yy for t, yy in zip(toxic, y))
            res[part] = {"recall": tp / sum(y), "fpr": fp / (len(y) - sum(y)), "hidden": sum(toxic), "n": len(sub)}
        res["tx_example"] = "0x" + events[rows[0]["postId"]]["transactionHash"].hex().removeprefix("0x")
        out["versions"][tag] = res
        print(tag, res)
    save("versions", out)


if __name__ == "__main__":
    if sys.argv[1] == "publish":
        run_publish(sys.argv[2])
    else:
        report()

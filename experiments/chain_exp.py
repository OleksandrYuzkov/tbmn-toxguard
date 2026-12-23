"""ЛР4: затримка підтвердження, навантаження і час головного сценарію на стенді docker compose.

python -m experiments.chain_exp latency    # локально: automine і блоки кожні 12 с, 5 серій
python -m experiments.chain_exp sepolia    # Sepolia: потрібні SEPOLIA_RPC_URL і DEPLOYER_PRIVATE_KEY у .env
python -m experiments.chain_exp micro      # окремо ML-сервіс, API і вузол: де межа кожного компонента
python -m experiments.chain_exp load       # 10, 50, 100, 200 одночасних авторів, 5 повторів
python -m experiments.chain_exp scenario   # повний сценарій від публікації до виведення коштів, 5 повторів
"""
import json
import os
import secrets
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
from web3 import Web3

from common.chain import Chain, content_hash, storage_ref
from experiments.common import RESULTS, repeat, save, stats

API = os.getenv("API_URL", "http://127.0.0.1:8000")
RPC = os.getenv("RPC_URL", "http://127.0.0.1:8545")
ML = os.getenv("ML_URL", "http://127.0.0.1:8001")
DEPLOY = RESULTS / "deployment_docker.json"
TEXTS = [
    "Thanks for the citation, the section reads much better now.",
    "You are a stupid idiot and nobody wants your edits here.",
    "I moved the paragraph about the bridge to the history section.",
    "Shut up, you worthless moron, go away from this page.",
]


def chain():
    if not DEPLOY.exists():
        cfg = httpx.get(f"{API}/api/config").json()
        DEPLOY.write_text(json.dumps({"chainId": cfg["chainId"], **cfg["addresses"]}))
    return Chain(RPC, DEPLOY)


def rpc(c, method, params):
    r = c.w3.provider.make_request(method, params)
    if "error" in r:
        raise RuntimeError(r["error"])
    return r.get("result")


def fresh_accounts(c, n):
    out = []
    for _ in range(n):
        a = Web3.to_checksum_address("0x" + secrets.token_hex(20))
        rpc(c, "hardhat_setBalance", [a, hex(10**20)])
        rpc(c, "hardhat_impersonateAccount", [a])
        out.append(a)
    return out


class Decisions:
    """Один потік читає події DecisionRecorded і запам'ятовує, коли кожне рішення стало видно."""

    def __init__(self, c):
        self.c = c
        self.seen = {}
        self.block = c.w3.eth.block_number
        self.stop = False
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while not self.stop:
            head = self.c.w3.eth.block_number
            if head >= self.block:
                for ev in self.c.engine.events.DecisionRecorded.get_logs(from_block=self.block, to_block=head):
                    self.seen.setdefault(ev["args"]["postId"], (time.perf_counter(), ev["args"]["scoreBps"]))
                self.block = head + 1
            time.sleep(0.1)

    def wait(self, post_id, timeout=300):
        t0 = time.perf_counter()
        while post_id not in self.seen:
            if time.perf_counter() - t0 > timeout:
                return None
            time.sleep(0.05)
        return self.seen[post_id]


def publish(c, http, author, text):
    """Той самий шлях, що в інтерфейсі: текст в API, хеш у ланцюг, зв'язок запису з postId."""
    t = {}
    t0 = time.perf_counter()
    rec = http.post(f"{API}/api/posts", json={"text": text, "author": author}).raise_for_status().json()
    t1 = time.perf_counter()
    h = c.registry.functions.createPost(rec["contentHash"], rec["ref"]).transact({"from": author})
    t2 = time.perf_counter()
    rc = c.w3.eth.wait_for_transaction_receipt(h, poll_latency=0.05)
    t3 = time.perf_counter()
    post_id = c.registry.events.PostCreated().process_receipt(rc)[0]["args"]["postId"]
    http.post(f"{API}/api/posts/{rec['id']}/link", json={"postId": post_id, "txHash": rc.transactionHash.to_0x_hex()})
    t4 = time.perf_counter()
    t.update(api_save=t1 - t0, tx_send=t2 - t1, tx_confirm=t3 - t2, link=t4 - t3, start=t0, confirmed=t3, linked=t4)
    return post_id, t


def latency():
    c = chain()
    accs = fresh_accounts(c, 20)
    out = {}

    def series(mode):
        def run(k):
            vals = []
            lock = threading.Lock()

            def one(i):
                time.sleep(i * 0.6 if mode == "interval12" else 0)
                body = f"latency {mode} {k} {i} {uuid.uuid4()}"
                salt = "0x" + secrets.token_hex(32)
                t0 = time.perf_counter()
                h = c.registry.functions.createPost(content_hash(salt, body), storage_ref(body)).transact({"from": accs[i]})
                c.w3.eth.wait_for_transaction_receipt(h, poll_latency=0.05)
                with lock:
                    vals.append(time.perf_counter() - t0)

            if mode == "automine":
                for i in range(20):
                    one(i)
            else:
                with ThreadPoolExecutor(20) as ex:
                    list(ex.map(one, range(20)))
            print(mode, k, stats(vals), flush=True)
            return vals
        return repeat(run, 5, mode)

    out["automine"] = series("automine")
    rpc(c, "evm_setAutomine", [False])
    rpc(c, "evm_setIntervalMining", [12000])
    try:
        out["interval12"] = series("interval12")
    finally:
        rpc(c, "evm_setIntervalMining", [0])
        rpc(c, "evm_setAutomine", [True])
    flat = {k: stats([x for s in v for x in s]) for k, v in out.items()}
    save("latency_local", {"series": out, "summary": flat, "tx_per_series": 20, "series_count": 5})


def sepolia():
    from dotenv import dotenv_values
    env = {**dotenv_values(os.path.join(os.path.dirname(__file__), "..", ".env")), **os.environ}
    w3 = Web3(Web3.HTTPProvider(env["SEPOLIA_RPC_URL"]))
    acct = w3.eth.account.from_key(env["DEPLOYER_PRIVATE_KEY"])

    def run(k):
        vals = []
        for i in range(5):
            nonce = w3.eth.get_transaction_count(acct.address, "pending")
            fee = w3.eth.max_priority_fee
            base = w3.eth.get_block("latest")["baseFeePerGas"]
            tx = {"to": acct.address, "value": 0, "gas": 21000, "nonce": nonce, "chainId": 11155111,
                  "maxPriorityFeePerGas": fee, "maxFeePerGas": base * 2 + fee}
            raw = acct.sign_transaction(tx).raw_transaction
            t0 = time.perf_counter()
            h = w3.eth.send_raw_transaction(raw)
            rc = w3.eth.wait_for_transaction_receipt(h, timeout=300, poll_latency=0.5)
            t1 = time.perf_counter()
            while w3.eth.block_number < rc.blockNumber + 1:
                time.sleep(0.5)
            vals.append({"inclusion_s": t1 - t0, "two_conf_s": time.perf_counter() - t0, "tx": h.hex(), "block": rc.blockNumber})
            print(k, vals[-1], flush=True)
        return vals

    series = repeat(run, 5, "sepolia")
    flat = [x for s in series for x in s]
    save("latency_sepolia", {"series": series, "summary": {"inclusion": stats([x["inclusion_s"] for x in flat]),
                                                          "two_conf": stats([x["two_conf_s"] for x in flat])}})


def hammer(fn, total, conc):
    t0 = time.perf_counter()
    with ThreadPoolExecutor(conc) as ex:
        lat = list(ex.map(lambda i: fn(i), range(total)))
    wall = time.perf_counter() - t0
    return {"throughput_rps": total / wall, "latency": stats(lat), "wall_s": wall}


def timed(f):
    def g(i):
        t0 = time.perf_counter()
        f(i)
        return time.perf_counter() - t0
    return g


def micro():
    c = chain()
    http = httpx.Client(timeout=60, limits=httpx.Limits(max_connections=200))
    accs = fresh_accounts(c, 100)
    tests = {
        "ml_predict": lambda i: http.post(f"{ML}/predict", json={"text": TEXTS[i % 4] + f" {i}"}).raise_for_status(),
        "api_read": lambda i: http.get(f"{API}/api/posts").raise_for_status(),
        "api_write": lambda i: http.post(f"{API}/api/posts", json={"text": f"micro {i} {uuid.uuid4()}", "author": accs[i % 100]}).raise_for_status(),
        "chain_tx": lambda i: c.w3.eth.wait_for_transaction_receipt(
            c.registry.functions.createPost("0x" + secrets.token_hex(32), "0x" + secrets.token_hex(32)).transact({"from": accs[i % 100]}), poll_latency=0.05),
    }
    out = {}
    for name, fn in tests.items():
        out[name] = {}
        for conc in (1, 10, 50):
            out[name][conc] = repeat(lambda k: hammer(timed(fn), 100, conc), 5, f"{name} {conc}")
            print(name, conc, [round(r["throughput_rps"], 1) for r in out[name][conc]], flush=True)
    save("micro", {"requests_per_run": 100, "runs": 5, "results": out})


def load():
    c = chain()
    levels = [10, 50, 100, 200]
    accs = fresh_accounts(c, max(levels))
    out = {"levels": levels, "repeats": 5, "runs": {}}
    for n in levels:
        def run(k):
            dec = Decisions(c)
            http = httpx.Client(timeout=120, limits=httpx.Limits(max_connections=n + 10))
            barrier = threading.Barrier(n)

            def user(i):
                barrier.wait()
                pid, t = publish(c, http, accs[i], f"{TEXTS[i % 4]} load {n} {k} {i}")
                seen = dec.wait(pid)
                if seen is None:
                    return {**t, "decision": None}
                return {**t, "oracle_wait": seen[0] - t["confirmed"], "end_to_end": seen[0] - t["start"]}

            t0 = time.perf_counter()
            with ThreadPoolExecutor(n) as ex:
                rows = list(ex.map(user, range(n)))
            wall = time.perf_counter() - t0
            dec.stop = True
            ok = [r for r in rows if r.get("end_to_end") is not None]
            res = {"users": n, "wall_s": wall, "decisions_per_s": len(ok) / wall, "lost": n - len(ok),
                   "end_to_end": stats([r["end_to_end"] for r in ok]),
                   "components": {k: stats([r[k] for r in ok]) for k in ("api_save", "tx_send", "tx_confirm", "link", "oracle_wait")}}
            print(n, k, round(res["decisions_per_s"], 2), "e2e p95", round(res["end_to_end"]["p95"], 2), "lost", res["lost"], flush=True)
            return res
        out["runs"][n] = repeat(run, 5, f"load {n}")
    save("load", out)


def scenario():
    c = chain()
    cfg = httpx.get(f"{API}/api/config").json()["params"]
    period = int(cfg["commitPeriod"])
    http = httpx.Client(timeout=60)
    dec = Decisions(c)

    def run(k):
        author, *jurors = fresh_accounts(c, 4)
        steps = []

        def tx(label, fn, actor, value=0):
            t0 = time.perf_counter()
            h = fn.transact({"from": actor, "value": value})
            rc = c.w3.eth.wait_for_transaction_receipt(h, poll_latency=0.05)
            steps.append({"step": label, "component": "ланцюг", "s": time.perf_counter() - t0, "gas": rc.gasUsed})
            return rc

        bond = int(cfg["jurorBond"])
        for j in jurors:
            tx("joinJury", c.court.functions.joinJury(), j, bond)
        pid, t = publish(c, http, author, f"The word idiot originally meant a private person in ancient Greek. run {k}")
        steps += [{"step": "API: збереження тексту", "component": "API і БД", "s": t["api_save"]},
                  {"step": "createPost", "component": "ланцюг", "s": t["tx_send"] + t["tx_confirm"]},
                  {"step": "API: зв'язок з postId", "component": "API і БД", "s": t["link"]}]
        seen = dec.wait(pid)
        steps.append({"step": "оракул: подія -> модель -> submitDecision", "component": "оракул і модель", "s": seen[0] - t["linked"]})
        t0 = time.perf_counter()
        http.get(f"{API}/api/posts/{pid}/explain").raise_for_status()
        steps.append({"step": "LIME-пояснення", "component": "оракул і модель", "s": time.perf_counter() - t0})
        stake = int(cfg["appealStake"])
        tx("openAppeal", c.court.functions.openAppeal(pid), author, stake)
        aid = c.court.functions.appealCount().call()
        jurors = c.court.functions.getJurors(aid).call()
        for j in jurors:
            rpc(c, "hardhat_impersonateAccount", [j])
        votes = [i % 3 != 2 for i in range(len(jurors))]
        salts = ["0x" + secrets.token_hex(32) for _ in jurors]
        for j, v, s in zip(jurors, votes, salts):
            cm = c.court.functions.commitmentOf(aid, v, s, j).call()
            tx("commitVote", c.court.functions.commitVote(aid, cm), j)
        rpc(c, "evm_increaseTime", [period])
        rpc(c, "evm_mine", [])
        for j, v, s in zip(jurors, votes, salts):
            tx("revealVote", c.court.functions.revealVote(aid, v, s), j)
        rpc(c, "evm_increaseTime", [period])
        rpc(c, "evm_mine", [])
        tx("resolve", c.court.functions.resolve(aid), author)
        tx("withdraw", c.court.functions.withdraw(), jurors[0])
        state = c.get_post(pid)["state"]
        total = sum(s["s"] for s in steps)
        print(k, state, round(total, 2), "s", flush=True)
        return {"post": pid, "final_state": state, "steps": steps, "active_s": total, "score_bps": seen[1]}

    runs = repeat(run, 5, "scenario")
    save("scenario", {"runs": runs, "phase_period_s_local": period, "phase_period_s_real": 86400,
                      "active": stats([r["active_s"] for r in runs])})


if __name__ == "__main__":
    {"latency": latency, "sepolia": sepolia, "micro": micro, "load": load, "scenario": scenario}[sys.argv[1]]()

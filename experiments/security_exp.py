"""ЛР4: практична перевірка атак на власну систему і поведінки при відмовах (стенд docker compose).

python -m experiments.security_exp attacks
python -m experiments.security_exp failures
"""
import json
import re
import secrets
import subprocess
import sys
import time

import httpx
from eth_account import Account
from eth_account.messages import encode_typed_data
from eth_utils import keccak
from web3 import Web3

from common.chain import abi, content_hash, storage_ref
from experiments.chain_exp import API, Decisions, chain, fresh_accounts, publish, rpc
from experiments.common import load, ROOT, save

ORACLE_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
UI = dict(re.findall(r"^\s+(\w+): \"([^\"]+)\"", (ROOT / "frontend" / "app.js").read_text(encoding="utf-8").split("const ERRORS")[1].split("};")[0], re.M))
SELECTORS = {}
for name in ("PostRegistry", "ModerationEngine", "AppealCourt"):
    for item in abi(name):
        if item["type"] == "error":
            sig = f"{item['name']}({','.join(i['type'] for i in item['inputs'])})"
            SELECTORS["0x" + keccak(text=sig)[:4].hex()] = item["name"]


def revert_name(fn, sender, value=0):
    """Виконує виклик як eth_call від імені sender і повертає назву custom error або None, якщо виклик пройшов би."""
    try:
        fn.call({"from": sender, "value": value})
        return None
    except Exception as e:
        data = getattr(e, "data", None) or (e.args[1] if len(e.args) > 1 else None)
        if isinstance(data, dict):
            data = data.get("data")
        if isinstance(data, str) and data.startswith("0x") and len(data) >= 10:
            return SELECTORS.get(data[:10], data[:10])
        return type(e).__name__ + ": " + str(e)[:120]


def compose(*args):
    return subprocess.run(["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")


def psql(sql):
    r = compose("exec", "-T", "db", "psql", "-U", "toxguard", "-d", "toxguard", "-t", "-A", "-c", sql)
    return r.stdout.strip()


def row(attack, target, how, expected, got, blocked, ui=None, **extra):
    r = {"attack": attack, "target": target, "how": how, "expected": expected, "got": got, "blocked": blocked, "user_sees": ui, **extra}
    print(json.dumps(r, ensure_ascii=False), flush=True)
    return r


def attacks():
    c = chain()
    http = httpx.Client(timeout=60)
    dec = Decisions(c)
    author, eve = fresh_accounts(c, 2)
    admin = c.w3.eth.accounts[0]
    oracle = Account.from_key(ORACLE_KEY).address
    model = json.loads(httpx.get(f"{API}/api/config").text)["model"]["modelId"]
    out = []

    pid, _ = publish(c, http, author, "Fresh post for the attack tests, nothing toxic here at all.")
    dec.wait(pid)
    post = c.get_post(pid)

    got = revert_name(c.engine.functions.submitDecision(pid, model, post["contentHash"], 100, 0), eve)
    out.append(row("Виклик без ролі", "ModerationEngine.submitDecision", "звичайна адреса надсилає рішення моделі", "AccessControlUnauthorizedAccount",
                   got, got == "AccessControlUnauthorizedAccount", UI.get(got)))
    got = revert_name(c.registry.functions.pause(), eve)
    out.append(row("Виклик без ролі", "PostRegistry.pause", "звичайна адреса ставить реєстр на паузу", "AccessControlUnauthorizedAccount",
                   got, got == "AccessControlUnauthorizedAccount", UI.get(got)))
    got = revert_name(c.registry.functions.setState(pid, 2), eve)
    out.append(row("Виклик без ролі", "PostRegistry.setState", "звичайна адреса сама відновлює допис", "AccessControlUnauthorizedAccount",
                   got, got == "AccessControlUnauthorizedAccount", UI.get(got)))

    fake = Account.create()
    p2, _ = publish(c, http, author, "Second post, the fake oracle tries to decide it first.")
    compose("stop", "oracle")
    try:
        p3, _ = publish(c, http, author, "Third post while the real oracle is stopped.")
        h3 = c.get_post(p3)["contentHash"]
        got = revert_name(c.engine.functions.submitDecision(p3, model, h3, 9999, 1), fake.address)
        out.append(row("Підроблений оракул", "ModerationEngine.submitDecision", "нова адреса без ORACLE_ROLE надсилає рішення 99,99 %",
                       "AccessControlUnauthorizedAccount", got, got == "AccessControlUnauthorizedAccount", UI.get(got)))
        deadline = c.w3.eth.get_block("latest")["timestamp"] + 3600
        typed = {
            "domain": {"name": "ToxGuard", "version": "1", "chainId": c.chain_id, "verifyingContract": c.engine.address},
            "types": {"Decision": [{"name": "postId", "type": "uint256"}, {"name": "modelId", "type": "bytes32"},
                                   {"name": "inputHash", "type": "bytes32"}, {"name": "scoreBps", "type": "uint16"},
                                   {"name": "labels", "type": "uint8"}, {"name": "deadline", "type": "uint256"}]},
            "primaryType": "Decision",
            "message": {"postId": p3, "modelId": model, "inputHash": h3, "scoreBps": 9999, "labels": 1, "deadline": deadline},
        }
        sig = Account.sign_message(encode_typed_data(full_message=typed), fake.key).signature
        got = revert_name(c.engine.functions.submitDecisionBySig(p3, model, h3, 9999, 1, deadline, sig), eve)
        out.append(row("Підроблений оракул", "ModerationEngine.submitDecisionBySig", "рішення підписане чужим ключем (EIP-712), відправляє будь-хто",
                       "NotOracle", got, got == "NotOracle", UI.get(got)))
        got = revert_name(c.engine.functions.submitDecision(p3, "0x" + secrets.token_hex(32), h3, 100, 0), oracle)
        out.append(row("Незареєстрована модель", "ModerationEngine.submitDecision", "справжній ключ оракула, але modelId якого немає в реєстрі",
                       "UnknownModel", got, got == "UnknownModel", UI.get(got)))
        got = revert_name(c.engine.functions.submitDecision(p3, model, "0x" + secrets.token_hex(32), 100, 0), oracle)
        out.append(row("Рішення не для того тексту", "ModerationEngine.submitDecision", "справжній оракул, але хеш входу іншого тексту",
                       "HashMismatch", got, got == "HashMismatch", UI.get(got)))
    finally:
        compose("start", "oracle")
    dec.wait(p3, 120)

    d = c.get_decision(pid)
    got = revert_name(c.engine.functions.submitDecision(pid, model, post["contentHash"], 9999, 1), oracle)
    out.append(row("Повторна відправка результату", "ModerationEngine.submitDecision", "справжній оракул удруге надсилає рішення вже вирішеного допису з іншою оцінкою",
                   "NotPending", got, got == "NotPending", UI.get(got), first_score=d["scoreBps"]))
    rpc(c, "hardhat_impersonateAccount", [oracle])
    before = len(c.engine.events.DecisionRecorded.get_logs(from_block=0, argument_filters={"postId": pid}))
    compose("restart", "oracle")
    time.sleep(12)
    after = len(c.engine.events.DecisionRecorded.get_logs(from_block=0, argument_filters={"postId": pid}))
    out.append(row("Повторна відправка результату", "оракул", "перезапуск оракула з тим самим курсором: чи не надішле він рішення вдруге",
                   "1 подія DecisionRecorded на допис", f"{before} до, {after} після", before == after == 1))

    rec = http.post(f"{API}/api/posts", json={"text": "You are a stupid idiot.", "author": author}).json()
    psql(f"UPDATE posts SET text = 'Have a nice day, friend.' WHERE id = '{rec['id']}'")
    h = c.registry.functions.createPost(rec["contentHash"], rec["ref"]).transact({"from": author})
    rc = c.w3.eth.wait_for_transaction_receipt(h)
    p4 = c.registry.events.PostCreated().process_receipt(rc)[0]["args"]["postId"]
    http.post(f"{API}/api/posts/{rec['id']}/link", json={"postId": p4, "txHash": rc.transactionHash.to_0x_hex()})
    time.sleep(8)
    ver = http.get(f"{API}/api/posts/{p4}/verify").json()
    log = [x for x in http.get(f"{API}/api/oracle/log").json() if x.get("postId") == p4]
    out.append(row("Підміна файлу", "сховище (PostgreSQL)", "адміністратор БД замінює образливий текст нейтральним після підрахунку хешу",
                   "оракул відмовляється оцінювати, перевірка показує розбіжність",
                   {"state": c.get_post(p4)["state"], "decision": c.get_decision(p4) is not None and c.get_decision(p4)["decidedAt"] > 0,
                    "verify": ver.get("ok"), "oracle": [x.get("action") for x in log]},
                   c.get_post(p4)["state"] == "Pending" and ver.get("ok") is False, "Текст підмінено: хеш не збігається з ланцюгом"))

    weird = {
        "нульовий байт": "abc\u0000def",
        "порожній рядок": "",
        "лише пробіли": "     ",
        "5001 символ": "a" * 5001,
        "SQL-ін'єкція": "'; DROP TABLE posts; --",
        "HTML/JS": "<img src=x onerror=alert(1)>",
        "невидимі символи в образі": "id\u200bi\u200bot, you are an i\u200bdiot",
        "автор не адреса": None,
    }
    for name, text in weird.items():
        body = {"text": text if text is not None else "hello", "author": author if text is not None else "not-an-address"}
        r = http.post(f"{API}/api/posts", json=body)
        detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else r.text[:100]
        if isinstance(detail, list):
            detail = detail[0].get("msg")
        out.append(row("Аномальні вхідні дані", "API POST /api/posts", name, "відхилено з поясненням або збережено безпечно",
                       {"status": r.status_code, "detail": detail}, r.status_code in (201, 422, 400), detail))
    tables = psql("SELECT count(*) FROM posts")
    out.append(row("Аномальні вхідні дані", "PostgreSQL", "після SQL-ін'єкції таблиця на місці", "таблиця posts існує", tables, tables.isdigit()))
    zw = http.post(f"{API}/api/posts", json={"text": "id\u200bi\u200bot, you are an i\u200bdiot", "author": author}).json()
    ml = httpx.post("http://127.0.0.1:8001/predict", json={"text": zw["text"]}).json()
    ml_clean = httpx.post("http://127.0.0.1:8001/predict", json={"text": "idiot, you are an idiot"}).json()
    out.append(row("Обхід моделі", "ML-сервіс", "образа з невидимими символами нульової ширини", "оцінка не нижча за порогову",
                   {"with_zwsp": ml["scoreBps"], "clean": ml_clean["scoreBps"]}, ml["toxic"], None))

    juror = fresh_accounts(c, 1)[0]
    bond = int(json.loads(httpx.get(f"{API}/api/config").text)["params"]["jurorBond"])
    got = revert_name(c.court.functions.joinJury(), juror, bond // 2)
    out.append(row("Дешевий присяжний", "AppealCourt.joinJury", "вступ у журі з половиною застави", "BondTooLow", got, got == "BondTooLow", UI.get(got)))

    crowd = fresh_accounts(c, 6)
    for j in crowd:
        c.court.functions.joinJury().transact({"from": j, "value": bond})
    victim = fresh_accounts(c, 1)[0]
    pid, _ = publish(c, http, victim, "You are a stupid idiot and everyone hates you.")
    wait_decided(c, pid)
    stake = int(json.loads(httpx.get(f"{API}/api/config").text)["params"]["appealStake"])
    c.w3.eth.wait_for_transaction_receipt(c.court.functions.openAppeal(pid).transact({"from": victim, "value": stake}))
    aid = c.court.functions.appealCount().call()
    chosen = set(c.court.functions.getJurors(aid).call())
    outsider = next(j for j in crowd if j not in chosen)
    got = revert_name(c.court.functions.commitVote(aid, "0x" + secrets.token_hex(32)), outsider)
    out.append(row("Самопризначення в журі", "AppealCourt.commitVote", "присяжний поза жеребом голосує у справі", "NotSelected",
                   got, got == "NotSelected", UI.get(got)))

    spam = fresh_accounts(c, 1)[0]
    c.w3.eth.wait_for_transaction_receipt(
        c.registry.functions.createPost("0x" + secrets.token_hex(32), "0x" + secrets.token_hex(32)).transact({"from": spam}))
    honest, _ = publish(c, http, fresh_accounts(c, 1)[0], "Thanks for the detailed answer, it helped a lot.")
    took = wait_decided(c, honest, 180)
    out.append(row("Блокування оракула", "оракул", "допис у ланцюгу з вигаданим storageRef, тексту в сховищі немає ніколи",
                   "оракул пропускає такий допис і обробляє наступні", None if took is None else round(took, 1),
                   took is not None, grace_s=60))
    save("attacks", {"results": out, "blocked": sum(r["blocked"] for r in out), "total": len(out)})


def wait_decided(c, pid, timeout=120):
    t0 = time.perf_counter()
    while c.get_post(pid)["state"] == "Pending":
        if time.perf_counter() - t0 > timeout:
            return None
        time.sleep(0.5)
    return time.perf_counter() - t0


def failures():
    c = chain()
    http = httpx.Client(timeout=30)
    author = fresh_accounts(c, 1)[0]
    out = []

    for svc, label in (("oracle", "оракул"), ("ml", "ML-сервіс")):
        compose("stop", svc)
        t_down = time.time()
        ids = [publish(c, http, author, f"Outage test {svc} {i}, you idiot." if i % 2 else f"Outage test {svc} {i}, thanks.")[0] for i in range(5)]
        time.sleep(10)
        pending = [c.get_post(i)["state"] for i in ids]
        api_view = http.get(f"{API}/api/posts/{ids[0]}").json()
        compose("start", svc)
        t0 = time.perf_counter()
        done = [wait_decided(c, i, 180) for i in ids]
        recovery = time.perf_counter() - t0
        dup = [len(c.engine.events.DecisionRecorded.get_logs(from_block=0, argument_filters={"postId": i})) for i in ids]
        out.append({"failure": f"недоступний {label}", "posts": ids, "states_during": pending,
                    "api_during": {"state": api_view.get("chain", {}).get("state"), "decision": api_view.get("decision")},
                    "recovered_all": all(x is not None for x in done), "recovery_s": recovery, "decisions_per_post": dup,
                    "lost": sum(x is None for x in done), "outage_s": time.time() - t_down})
        print(json.dumps(out[-1], ensure_ascii=False), flush=True)

    p_ok, _ = publish(c, http, author, "Written before the database outage.")
    compose("stop", "db")
    time.sleep(3)
    r = http.post(f"{API}/api/posts", json={"text": "Written during the database outage.", "author": author})
    chain_read = c.get_post(p_ok)["state"]
    r_get = http.get(f"{API}/api/posts/{p_ok}")
    compose("start", "db")
    time.sleep(8)
    r2 = http.post(f"{API}/api/posts", json={"text": "Written after the database came back.", "author": author})
    after = http.get(f"{API}/api/posts/{p_ok}")
    out.append({"failure": "недоступне сховище (PostgreSQL)",
                "write_during": {"status": r.status_code, "body": r.text[:200]},
                "read_during": {"status": r_get.status_code, "body": r_get.text[:200]},
                "chain_readable_during": chain_read,
                "write_after": r2.status_code, "old_post_after": after.status_code,
                "text_kept": after.status_code == 200 and after.json().get("text") == "Written before the database outage."})
    print(json.dumps(out[-1], ensure_ascii=False), flush=True)

    admin = c.w3.eth.accounts[0]
    c.w3.eth.wait_for_transaction_receipt(c.registry.functions.pause().transact({"from": admin}))
    try:
        rec = http.post(f"{API}/api/posts", json={"text": "Post during pause.", "author": author}).json()
        got = revert_name(c.registry.functions.createPost(rec["contentHash"], rec["ref"]), author)
        try:
            c.registry.functions.createPost(rec["contentHash"], rec["ref"]).transact({"from": author, "gas": 300000})
            sent = "надіслано"
        except Exception as e:
            sent = type(e).__name__
    finally:
        c.w3.eth.wait_for_transaction_receipt(c.registry.functions.unpause().transact({"from": admin}))
    out.append({"failure": "відхилена транзакція (реєстр на паузі)", "revert": got, "user_sees": UI.get(got), "send": sent,
                "text_kept_in_db": http.get(f"{API}/api/posts").status_code == 200,
                "note": "текст лишився в БД без postId; після зняття паузи користувач надсилає createPost ще раз"})
    print(json.dumps(out[-1], ensure_ascii=False), flush=True)
    save("failures", {"results": out})


def summary():
    """Коротка зведена таблиця з уже збережених результатів."""
    a = load("attacks")
    for r in a["results"]:
        got = r["got"] if isinstance(r["got"], str) else json.dumps(r["got"], ensure_ascii=False)
        print(f"{'OK  ' if r['blocked'] else 'FAIL'} {r['attack']:<30} {r['target'][:34]:<34} {got[:60]}")
    print(f"заблоковано {a['blocked']} з {a['total']}")
    for r in load("failures")["results"]:
        keys = [k for k in ("recovery_s", "lost", "revert", "text_kept", "text_kept_in_db") if k in r]
        extra = ", ".join(f"{k}={round(r[k], 2) if isinstance(r[k], float) else r[k]}" for k in keys)
        if "write_during" in r:
            extra = f"запис {r['write_during']['status']}, читання {r['read_during']['status']}, ланцюг читається, " + extra
        print(f"відмова: {r['failure']}: {extra}")


if __name__ == "__main__":
    {"attacks": attacks, "failures": failures, "summary": summary}[sys.argv[1]]()

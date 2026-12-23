"""Сервіс-оракул: PostCreated -> текст зі сховища -> ML-сервіс -> submitDecision."""
import logging
import os
import time

import httpx
from eth_account import Account

from common import chain as chainmod
from common.db import Processed, find_by_ref, get_cursor, journal, make_engine, session_factory, set_cursor

log = logging.getLogger("oracle")
CURSOR = "oracle"


class Retry(Exception):
    """Тимчасова помилка: подію треба обробити повторно."""


def backoff(fn, attempts, base, what):
    for i in range(1, attempts + 1):
        try:
            return fn(), i
        except Exception as e:
            if i == attempts:
                raise Retry(f"{what}: {e.__class__.__name__}: {str(e)[:120]}") from e
            wait = base * 2 ** (i - 1)
            log.warning("%s: спроба %d не вдалася (%s), чекаю %.1f с", what, i, e.__class__.__name__, wait)
            time.sleep(wait)


class Oracle:
    def __init__(self, chain, session_factory, ml_url, key, model_id=None, confirmations=0, attempts=4, base_delay=0.5,
                 batch=500, http=None, text_grace=60.0):
        self.c = chain
        self.S = session_factory
        self.ml_url = ml_url.rstrip("/")
        self.acct = Account.from_key(key)
        self.confirmations = confirmations
        self.attempts = attempts
        self.base_delay = base_delay
        self.batch = batch
        self.http = http or httpx.Client(timeout=30)
        self.model_id = model_id
        self.text_grace = text_grace
        self._first_miss = {}

    def ensure_role(self):
        role = self.c.engine.functions.ORACLE_ROLE().call()
        if not self.c.engine.functions.hasRole(role, self.acct.address).call():
            raise SystemExit(f"адреса {self.acct.address} не має ORACLE_ROLE")

    def predict(self, text):
        def call():
            r = self.http.post(f"{self.ml_url}/predict", json={"text": text})
            r.raise_for_status()
            return r.json()
        return backoff(call, self.attempts, self.base_delay, "ML-сервіс")

    def send(self, post_id, model_id, input_hash, score, labels):
        fn = self.c.engine.functions.submitDecision(post_id, bytes.fromhex(model_id[2:]), bytes.fromhex(input_hash[2:]),
                                                    score, labels)
        w3 = self.c.w3

        def call():
            nonce = w3.eth.get_transaction_count(self.acct.address, "pending")
            tx = fn.build_transaction({"from": self.acct.address, "nonce": nonce, "chainId": self.c.chain_id})
            signed = self.acct.sign_transaction(tx)
            h = w3.eth.send_raw_transaction(signed.raw_transaction)
            rc = w3.eth.wait_for_transaction_receipt(h, timeout=180)
            if rc["status"] != 1:
                raise RuntimeError("транзакцію відхилено")
            return rc
        return backoff(call, self.attempts, self.base_delay, "транзакція")

    def age(self, block):
        """Скільки секунд минуло від блоку з подією: за часом ланцюга або від першого разу, коли оракул її побачив."""
        eth = self.c.w3.eth
        seen = time.monotonic() - self._first_miss.setdefault(block, time.monotonic())
        return max(eth.get_block("latest")["timestamp"] - eth.get_block(block)["timestamp"], seen)

    def handle(self, ev):
        a = ev["args"]
        post_id = a["postId"]
        ref = "0x" + a["storageRef"].hex()
        with self.S() as s:
            done = s.get(Processed, post_id)
            if done and done.status in ("decided", "rejected", "skipped"):
                return "duplicate"
            state = self.c.get_post(post_id)["state"]
            if state != "Pending":
                s.merge(Processed(post_id=post_id, status="skipped"))
                journal(s, post_id, "skip", reason=f"стан {state}, рішення вже є")
                return "skip"
            rec = find_by_ref(s, ref)
            if rec is None:
                if self.age(ev["blockNumber"]) < self.text_grace:
                    journal(s, post_id, "retry", reason="текст ще не збережено")
                    raise Retry(f"допис {post_id}: текст не знайдено")
                s.merge(Processed(post_id=post_id, status="skipped"))
                journal(s, post_id, "skip", reason=f"текст не з'явився за {self.text_grace:.0f} с, допис пропущено")
                log.warning("допис %d: текст так і не з'явився, пропускаю", post_id)
                return "no_text"
            on_chain = "0x" + a["contentHash"].hex()
            local = chainmod.content_hash(rec.salt, rec.text)
            if local.lower() != on_chain.lower():
                s.merge(Processed(post_id=post_id, status="rejected"))
                journal(s, post_id, "reject", reason="хеш тексту не збігається з ланцюгом, текст підмінено",
                        expected=on_chain, actual=local)
                log.warning("допис %d: текст підмінено, рішення не надсилається", post_id)
                return "reject"
            if len(rec.text.split()) == 0:
                s.merge(Processed(post_id=post_id, status="rejected"))
                journal(s, post_id, "reject", reason="порожній текст")
                return "reject"
            res, tries = self.predict(rec.text)
            model_id = res["modelId"]
            if self.model_id and model_id.lower() != self.model_id.lower():
                raise Retry(f"ML-сервіс повернув модель {model_id}, очікувалась {self.model_id}")
            rc, tx_tries = self.send(post_id, model_id, local, res["scoreBps"], res["labels"])
            tx = "0x" + rc["transactionHash"].hex().removeprefix("0x")
            s.merge(Processed(post_id=post_id, status="decided", tx_hash=tx, attempts=tries + tx_tries - 1))
            journal(s, post_id, "decision", tx_hash=tx, modelId=model_id, scoreBps=res["scoreBps"], labels=res["labels"],
                    toxic=res["toxic"], gasUsed=rc["gasUsed"], mlAttempts=tries, txAttempts=tx_tries,
                    latencyMs=res.get("latencyMs"))
            log.info("допис %d: score %d bps, мітки %s, tx %s", post_id, res["scoreBps"], format(res["labels"], "06b"), tx)
            return "decision"

    def tick(self):
        """Один прохід: події від курсора до (останній блок - підтвердження). Повертає статистику."""
        head = self.c.w3.eth.block_number - self.confirmations
        with self.S() as s:
            start = get_cursor(s, CURSOR, self.c.start_block - 1) + 1
        stats = {"from": start, "to": head, "events": 0}
        if start > head + self.confirmations + 1:
            log.error("курсор (блок %d) попереду ланцюга (блок %d): вузол перезапущено з порожнім станом, стенд треба скинути", start, head)
            stats["chain_reset"] = True
            return stats
        if start > head:
            return stats
        to = min(head, start + self.batch - 1)
        stats["to"] = to
        events = sorted(self.c.logs(self.c.registry.events.PostCreated, from_block=start, to_block=to),
                        key=lambda e: (e["blockNumber"], e["logIndex"]))
        now = time.monotonic()
        for ev in events:
            self._first_miss.setdefault(ev["blockNumber"], now)
        for ev in events:
            stats["events"] += 1
            try:
                r = self.handle(ev)
                stats[r] = stats.get(r, 0) + 1
            except Retry as e:
                with self.S() as s:
                    set_cursor(s, CURSOR, ev["blockNumber"] - 1)
                    journal(s, ev["args"]["postId"], "error", reason=str(e))
                log.error("%s; продовжу з блоку %d", e, ev["blockNumber"])
                stats["retry"] = True
                return stats
        with self.S() as s:
            set_cursor(s, CURSOR, to)
        self._first_miss = {b: t for b, t in self._first_miss.items() if b > to}
        return stats

    def run(self, interval=2.0):
        self.ensure_role()
        log.info("оракул %s слухає PostCreated, ML %s", self.acct.address, self.ml_url)
        while True:
            try:
                st = self.tick()
                if st["events"]:
                    log.info("блоки %d-%d: %s", st["from"], st["to"], st)
            except Exception as e:
                log.error("помилка циклу: %s", e)
            time.sleep(interval)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    key = os.environ.get("ORACLE_PRIVATE_KEY")
    if not key:
        raise SystemExit("ORACLE_PRIVATE_KEY не задано")
    chain = None
    while chain is None:
        chainmod.from_env.cache_clear()
        chain = chainmod.from_env()
        if chain is None:
            log.info("чекаю на deployments і RPC")
            time.sleep(3)
    S = session_factory(make_engine())
    Oracle(chain, S, os.getenv("ML_SERVICE_URL", "http://localhost:8001"), key,
           model_id=os.getenv("EXPECTED_MODEL_ID") or None, confirmations=int(os.getenv("ORACLE_CONFIRMATIONS", "0")),
           text_grace=float(os.getenv("ORACLE_TEXT_GRACE", "60"))).run(float(os.getenv("ORACLE_INTERVAL", "2")))


if __name__ == "__main__":
    main()

import tempfile
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from common.chain import content_hash, storage_ref
from common.db import OracleLog, PostRecord, get_cursor, make_engine, session_factory
from oracle.service import Oracle

KEY = "0x" + "11" * 32
MODEL = "0x" + "aa" * 32


class W3:
    class eth:
        block_number = 10

        @staticmethod
        def get_block(n):
            return {"timestamp": int(time.time()) - (10 - (10 if n == "latest" else n)) * 12}


class Events:
    def __init__(self, store):
        self.PostCreated = store


class FakeChain:
    chain_id = 31337
    start_block = 0

    def __init__(self):
        self.w3 = W3()
        self.events = []
        self.posts = {}
        self.registry = type("R", (), {"events": Events("PostCreated")})()

    def add(self, post_id, block, rec, chash=None):
        h = chash or rec.content_hash
        self.posts[post_id] = {"state": "Pending", "contentHash": h}
        self.events.append({"blockNumber": block, "logIndex": 0, "args": {
            "postId": post_id, "storageRef": bytes.fromhex(rec.ref[2:]), "contentHash": bytes.fromhex(h[2:])}})

    def logs(self, event, from_block=None, to_block="latest"):
        return [e for e in self.events if from_block <= e["blockNumber"] <= to_block]

    def get_post(self, post_id):
        return self.posts[post_id]


class ML:
    def __init__(self, fail=0):
        self.fail = fail
        self.calls = 0

    def post(self, url, json):
        self.calls += 1
        req = httpx.Request("POST", url)
        if self.calls <= self.fail:
            return httpx.Response(503, request=req)
        toxic = "idiot" in json["text"]
        return httpx.Response(200, json={"scoreBps": 9500 if toxic else 300, "labels": 17 if toxic else 0,
                                         "toxic": toxic, "modelId": MODEL}, request=req)


@pytest.fixture
def env():
    S = session_factory(make_engine("sqlite:///" + str(Path(tempfile.mkdtemp()) / "o.db").replace("\\", "/")))
    chain = FakeChain()
    sent = []

    def make(ml=None):
        o = Oracle(chain, S, "http://ml", KEY, attempts=3, base_delay=0, http=ml or ML())
        o.send = lambda pid, mid, h, sc, lb: (sent.append(pid), chain.posts[pid].update(state="Hidden" if sc > 5000 else "Published"),
                                              ({"transactionHash": bytes.fromhex("ab" * 32), "gasUsed": 123000}, 1))[-1]
        return o
    return S, chain, sent, make


def record(S, text):
    import uuid
    rid = str(uuid.uuid4())
    salt = "0x" + "07" * 32
    r = PostRecord(id=rid, ref=storage_ref(rid), author="0x" + "ab" * 20, text=text, salt=salt, content_hash=content_hash(salt, text))
    with S() as s:
        s.add(r)
        s.commit()
    return r


def actions(S, post_id):
    with S() as s:
        return [l.action for l in s.scalars(select(OracleLog).where(OracleLog.post_id == post_id).order_by(OracleLog.id))]


def test_decision_sent_and_journaled(env):
    S, chain, sent, make = env
    chain.add(1, 3, record(S, "you are an idiot"))
    st = make().tick()
    assert sent == [1] and st["decision"] == 1 and actions(S, 1) == ["decision"]
    with S() as s:
        assert get_cursor(s, "oracle", -1) == 10


def test_restart_does_not_duplicate(env):
    S, chain, sent, make = env
    chain.add(2, 4, record(S, "nice"))
    make().tick()
    with S() as s:
        from common.db import set_cursor
        set_cursor(s, "oracle", 0)
    st = make().tick()
    assert sent == [2] and st.get("duplicate") == 1


def test_tampered_text_rejected(env):
    S, chain, sent, make = env
    rec = record(S, "original")
    chain.add(3, 5, rec, chash="0x" + "00" * 32)
    st = make().tick()
    assert sent == [] and st["reject"] == 1 and actions(S, 3) == ["reject"]


def test_transient_ml_failure_retried(env):
    S, chain, sent, make = env
    chain.add(4, 5, record(S, "hello"))
    ml = ML(fail=2)
    make(ml).tick()
    assert sent == [4] and ml.calls == 3


def test_ml_down_keeps_cursor_and_recovers(env):
    S, chain, sent, make = env
    chain.add(5, 6, record(S, "hello"))
    st = make(ML(fail=99)).tick()
    assert st.get("retry") and sent == []
    with S() as s:
        assert get_cursor(s, "oracle", -1) == 5
    make().tick()
    assert sent == [5] and actions(S, 5) == ["error", "decision"]


def test_not_pending_is_skipped(env):
    S, chain, sent, make = env
    chain.add(6, 7, record(S, "x"))
    chain.posts[6]["state"] = "Published"
    assert make().tick()["skip"] == 1 and sent == []


def test_missing_text_waits(env):
    S, chain, sent, make = env

    class R:
        ref = "0x" + "99" * 32
        content_hash = "0x" + "98" * 32
    chain.add(7, 8, R)
    st = make().tick()
    assert st.get("retry") and sent == []


def test_missing_text_does_not_block_queue(env):
    S, chain, sent, make = env

    class R:
        ref = "0x" + "97" * 32
        content_hash = "0x" + "96" * 32
    chain.add(8, 4, R)
    chain.add(9, 5, record(S, "you are an idiot"))
    st = make().tick()
    assert st["no_text"] == 1 and sent == [9] and actions(S, 8) == ["skip"]
    assert make().tick()["events"] == 0


def test_many_missing_texts_expire_together(env, monkeypatch):
    S, chain, sent, make = env

    class R:
        content_hash = "0x" + "95" * 32

        def __init__(self, i):
            self.ref = "0x" + f"{i:02x}" * 32
    for i in range(5):
        chain.add(20 + i, 9, R(40 + i))
    chain.add(30, 10, record(S, "you are an idiot"))
    o = make()
    assert o.tick().get("retry") and sent == []
    real = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: real() + 61)
    st = o.tick()
    assert st["no_text"] == 5 and sent == [30]

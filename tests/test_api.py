import httpx
from eth_utils import keccak
from sqlalchemy import select

from api.app import main
from common.chain import content_hash, storage_ref
from common.db import PostRecord
from tests.helpers import AUTHOR, create, linked


def test_create_returns_hash_matching_contract_formula(client):
    rec = create(client, "Привіт, світе")
    expected = "0x" + keccak(bytes.fromhex(rec["salt"][2:]) + "Привіт, світе".encode()).hex()
    assert rec["contentHash"] == expected
    assert rec["ref"] == storage_ref(rec["id"])
    assert len(rec["salt"]) == 66


def test_same_text_gets_different_salt_and_hash(client):
    a, b = create(client, "same"), create(client, "same")
    assert a["salt"] != b["salt"] and a["contentHash"] != b["contentHash"]


def test_rejects_bad_author(client):
    r = client.post("/api/posts", json={"text": "x", "author": "0x123"})
    assert r.status_code == 422


def test_rejects_empty_and_too_long_text(client):
    assert client.post("/api/posts", json={"text": "   ", "author": AUTHOR}).status_code == 422
    assert client.post("/api/posts", json={"text": "a" * 5001, "author": AUTHOR}).status_code == 422
    assert client.post("/api/posts", json={"text": "a\x00b", "author": AUTHOR}).status_code == 422


def test_link_checks_hash_on_chain(client, fake):
    rec = create(client, "text")
    fake.add(7, AUTHOR, "0x" + "00" * 32)
    r = client.post(f"/api/posts/{rec['id']}/link", json={"postId": 7, "txHash": "0x" + "ef" * 32})
    assert r.status_code == 409
    assert "хеш" in r.json()["detail"]


def test_link_checks_author_and_existence(client, fake):
    rec = create(client, "text")
    r = client.post(f"/api/posts/{rec['id']}/link", json={"postId": 99, "txHash": "0x" + "ef" * 32})
    assert r.status_code == 404
    fake.add(8, "0x" + "cc" * 20, rec["contentHash"])
    r = client.post(f"/api/posts/{rec['id']}/link", json={"postId": 8, "txHash": "0x" + "ef" * 32})
    assert r.status_code == 409


def test_link_rejects_bad_tx_hash(client):
    rec = create(client)
    assert client.post(f"/api/posts/{rec['id']}/link", json={"postId": 1, "txHash": "0x12"}).status_code == 422


def test_link_unknown_record(client):
    assert client.post("/api/posts/nope/link", json={"postId": 1, "txHash": "0x" + "ef" * 32}).status_code == 404


def test_post_cannot_be_linked_twice(client, fake):
    rec = linked(client, fake, 10)
    r = client.post(f"/api/posts/{rec['id']}/link", json={"postId": 11, "txHash": "0x" + "ef" * 32})
    assert r.status_code == 409


def test_feed_shows_chain_state_and_decision(client, fake):
    linked(client, fake, 20, "nice post")
    fake.decs[20] = {"modelId": "0x" + "11" * 32, "scoreBps": 120, "toxic": False}
    fake.posts[20]["state"] = "Published"
    items = client.get("/api/posts", params={"limit": 100}).json()["items"]
    item = next(i for i in items if i["postId"] == 20)
    assert item["chain"]["state"] == "Published" and item["decision"]["scoreBps"] == 120


def test_feed_pagination_limits(client):
    assert client.get("/api/posts", params={"limit": 0}).status_code == 422
    assert client.get("/api/posts", params={"limit": 101}).status_code == 422


def test_get_post_has_decision_tx(client, fake):
    linked(client, fake, 30)
    fake.decs[30] = {"modelId": "0x" + "11" * 32, "scoreBps": 9000, "toxic": True}
    body = client.get("/api/posts/30").json()
    assert body["decision"]["tx"].startswith("0x") and body["oracleLog"] == []


def test_get_unknown_post_404(client):
    assert client.get("/api/posts/424242").status_code == 404


def test_verify_real_and_tampered(client, fake):
    linked(client, fake, 40, "original text")
    assert client.get("/api/posts/40/verify").json()["ok"] is True
    with main._Session() as s:
        r = s.scalar(select(PostRecord).where(PostRecord.post_id == 40))
        r.text = "original text, edited"
        s.commit()
    v = client.get("/api/posts/40/verify").json()
    assert v["ok"] is False and v["storedMatches"] is False


def test_verify_offline_uses_stored_hash(offline, fake, client):
    linked(client, fake, 41, "abc")
    assert offline.get("/api/posts/41/verify").json()["ok"] is True


def test_config_and_audit_need_chain(offline):
    assert offline.get("/api/config").status_code == 503
    assert offline.get("/api/audit").status_code == 503


def test_audit_filters_by_model(client, fake):
    fake.decs[1] = {"modelId": "0x" + "11" * 32, "scoreBps": 1}
    fake.decs[2] = {"modelId": "0x" + "22" * 32, "scoreBps": 2}
    r = client.get("/api/audit", params={"model": "0x" + "22" * 32}).json()
    assert [d["postId"] for d in r["decisions"]] == [2]


def test_explain_proxies_and_caches(client, fake, monkeypatch):
    linked(client, fake, 50, "you are an idiot")
    calls = []

    def fake_post(url, json, timeout):
        calls.append(url)
        return httpx.Response(200, json={"score": 0.9, "factors": [{"word": "idiot", "weight": 0.7}]},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(main.httpx, "post", fake_post)
    a = client.get("/api/posts/50/explain").json()
    b = client.get("/api/posts/50/explain").json()
    assert a == b and a["factors"][0]["word"] == "idiot" and len(calls) == 1


def test_explain_ml_down_gives_502(client, fake, monkeypatch):
    linked(client, fake, 51, "some unique text 51")

    def down(*a, **k):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(main.httpx, "post", down)
    assert client.get("/api/posts/51/explain").status_code == 502


def test_health_without_chain(offline):
    assert offline.get("/api/health").json() == {"status": "ok", "chain": False}


def test_openapi_documents_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    for p in ("/api/posts", "/api/posts/{post_id}/verify", "/api/audit", "/api/drift"):
        assert p in paths


def test_content_hash_matches_solidity_vector():
    salt = "0x" + "01" * 32
    assert content_hash(salt, "abc") == "0x" + keccak(b"\x01" * 32 + b"abc").hex()


def test_storage_down_gives_clear_503(client, monkeypatch):
    from sqlalchemy.exc import OperationalError

    class Down:
        def __enter__(self):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(main, "_Session", lambda: Down())
    r = client.post("/api/posts", json={"text": "hello", "author": AUTHOR})
    assert r.status_code == 503
    assert "сховище" in r.json()["detail"]


def test_too_long_text_message_is_ukrainian(client):
    r = client.post("/api/posts", json={"text": "a" * 5001, "author": AUTHOR})
    assert "5000" in r.json()["detail"][0]["msg"] and "символів" in r.json()["detail"][0]["msg"]

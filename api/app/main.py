"""API ToxGuard: тексти дописів, перевірка цілісності, аудит з ланцюга, пояснення, дрейф."""
import json
import os
import re
import secrets
import uuid
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from api.app.drift import drift_report
from common import chain as chainmod
from common.db import Explanation, OracleLog, PostRecord, find_by_ref, make_engine, session_factory

ROOT = Path(__file__).resolve().parents[2]
FRONT = Path(os.getenv("FRONTEND_DIR", ROOT / "frontend"))
MODEL_DIR = Path(os.getenv("MODEL_DIR", ROOT / "ml" / "artifacts" / "serve"))
ML_URL = os.getenv("ML_SERVICE_URL", "http://localhost:8001")
ADDR = re.compile(r"^0x[0-9a-fA-F]{40}$")
TX = re.compile(r"^0x[0-9a-fA-F]{64}$")

app = FastAPI(title="ToxGuard API", version="1.0.0",
              description="Позаланцюгова частина ToxGuard: тексти дописів, перевірка цілісності, аудит рішень моделі з блокчейну.")
_engine = make_engine()
_Session = session_factory(_engine)
MAX_TEXT = 5000


@app.exception_handler(OperationalError)
def storage_down(request, exc):
    return JSONResponse(status_code=503, content={"detail": "сховище текстів тимчасово недоступне, дані в ланцюгу не втрачено; спробуйте за хвилину"})


def get_db():
    with _Session() as s:
        yield s


def get_chain():
    return chainmod.from_env()


class PostIn(BaseModel):
    text: str
    author: str

    @field_validator("author")
    @classmethod
    def check_author(cls, v):
        if not ADDR.match(v):
            raise ValueError("author має бути адресою 0x + 40 hex")
        return v.lower()

    @field_validator("text")
    @classmethod
    def check_text(cls, v):
        if not v.strip():
            raise ValueError("текст порожній")
        if len(v) > MAX_TEXT:
            raise ValueError(f"текст довший за {MAX_TEXT} символів")
        if "\x00" in v:
            raise ValueError("текст містить нульовий байт")
        return v


class LinkIn(BaseModel):
    postId: int = Field(ge=1)
    txHash: str

    @field_validator("txHash")
    @classmethod
    def check_tx(cls, v):
        if not TX.match(v):
            raise ValueError("txHash має бути 0x + 64 hex")
        return v.lower()


def public(r: PostRecord):
    return {"id": r.id, "ref": r.ref, "author": r.author, "text": r.text, "salt": r.salt, "contentHash": r.content_hash,
            "postId": r.post_id, "txHash": r.tx_hash, "createdAt": r.created_at.isoformat()}


def card():
    f = MODEL_DIR / "model_card.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


@app.get("/api/health", tags=["service"])
def health(chain=Depends(get_chain)):
    """Стан сервісу і підключення до ланцюга."""
    out = {"status": "ok", "chain": False}
    if chain:
        try:
            out.update(chain=True, block=chain.w3.eth.block_number, chainId=chain.chain_id)
        except Exception as e:
            out["chainError"] = str(e)[:200]
    return out


@app.get("/api/config", tags=["service"])
def config(chain=Depends(get_chain)):
    """Адреси, ABI і параметри для інтерфейсу."""
    if not chain:
        raise HTTPException(503, "ланцюг не налаштовано: задайте RPC_URL і DEPLOYMENT_FILE")
    d = chain.deployment
    return {
        "chainId": chain.chain_id,
        "network": d["network"],
        "rpcUrl": os.getenv("PUBLIC_RPC_URL", os.getenv("RPC_URL")),
        "explorer": "https://sepolia.etherscan.io" if d["network"] == "sepolia" else None,
        "addresses": {k: d[k] for k in ("PostRegistry", "ModerationEngine", "AppealCourt")},
        "abi": {k: chainmod.abi(k) for k in ("PostRegistry", "ModerationEngine", "AppealCourt")},
        "params": d["params"],
        "startBlock": int(d.get("startBlock", 0)),
        "model": card(),
        "devAccounts": d["network"] in ("localhost", "hardhat"),
    }


@app.post("/api/posts", status_code=201, tags=["posts"])
def create_post(body: PostIn, db=Depends(get_db)):
    """Зберігає текст із випадковою сіллю і повертає contentHash та storageRef для createPost."""
    r = PostRecord(id=str(uuid.uuid4()), author=body.author, text=body.text, salt="0x" + secrets.token_hex(32))
    r.content_hash = chainmod.content_hash(r.salt, r.text)
    r.ref = chainmod.storage_ref(r.id)
    db.add(r)
    db.commit()
    return public(r)


@app.post("/api/posts/{record_id}/link", tags=["posts"])
def link_post(record_id: str, body: LinkIn, db=Depends(get_db), chain=Depends(get_chain)):
    """Прив'язує запис до postId з ланцюга після підтвердження транзакції createPost."""
    r = db.get(PostRecord, record_id)
    if not r:
        raise HTTPException(404, "запис не знайдено")
    if r.post_id is not None and r.post_id != body.postId:
        raise HTTPException(409, f"запис уже прив'язано до допису {r.post_id}")
    if chain:
        try:
            p = chain.get_post(body.postId)
        except Exception:
            raise HTTPException(404, f"допису {body.postId} немає в ланцюгу")
        if p["contentHash"].lower() != r.content_hash.lower():
            raise HTTPException(409, "хеш у ланцюгу не збігається з текстом цього запису")
        if p["author"].lower() != r.author:
            raise HTTPException(409, "автор у ланцюгу інший")
    other = db.scalar(select(PostRecord).where(PostRecord.post_id == body.postId))
    if other and other.id != r.id:
        raise HTTPException(409, "цей postId уже прив'язано до іншого запису")
    r.post_id, r.tx_hash = body.postId, body.txHash
    db.commit()
    return public(r)


@app.get("/api/posts", tags=["posts"])
def list_posts(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), author: str | None = None,
               db=Depends(get_db), chain=Depends(get_chain)):
    """Стрічка дописів, новіші першими, зі станом з ланцюга."""
    q = select(PostRecord).where(PostRecord.post_id.is_not(None))
    if author:
        q = q.where(PostRecord.author == author.lower())
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(q.order_by(PostRecord.post_id.desc()).offset(offset).limit(limit)).all()
    items = []
    for r in rows:
        item = public(r)
        if chain:
            try:
                item["chain"] = chain.get_post(r.post_id)
                item["decision"] = chain.get_decision(r.post_id)
            except Exception:
                item["chain"] = None
        items.append(item)
    return {"total": total, "items": items}


def _record_by_post(db, post_id):
    r = db.scalar(select(PostRecord).where(PostRecord.post_id == post_id))
    if not r:
        raise HTTPException(404, f"допис {post_id} не знайдено в сховищі")
    return r


@app.get("/api/posts/{post_id}", tags=["posts"])
def get_post(post_id: int, db=Depends(get_db), chain=Depends(get_chain)):
    """Допис: текст, стан, рішення моделі з транзакцією, апеляція і журнал оракула."""
    r = _record_by_post(db, post_id)
    out = public(r)
    log = db.scalars(select(OracleLog).where(OracleLog.post_id == post_id).order_by(OracleLog.id)).all()
    out["oracleLog"] = [{"action": l.action, "tx": l.tx_hash, "detail": l.detail, "at": l.at.isoformat()} for l in log]
    if chain:
        out["chain"] = chain.get_post(post_id)
        out["decision"] = chain.get_decision(post_id)
        if out["decision"]:
            out["decision"]["tx"] = chain.decision_tx(post_id)
        out["appeal"] = chain.appeal_of(post_id)
    return out


@app.get("/api/posts/{post_id}/verify", tags=["integrity"])
def verify(post_id: int, db=Depends(get_db), chain=Depends(get_chain)):
    """Перераховує keccak256(сіль || текст) і порівнює з contentHash у ланцюгу."""
    r = _record_by_post(db, post_id)
    local = chainmod.content_hash(r.salt, r.text)
    out = {"postId": post_id, "computed": local, "stored": r.content_hash, "storedMatches": local == r.content_hash}
    if chain:
        on = chain.get_post(post_id)["contentHash"]
        out.update(onChain=on, ok=on.lower() == local.lower(),
                   contractCheck=chain.verify_content(post_id, r.salt, r.text))
    else:
        out["ok"] = out["storedMatches"]
    return out


@app.get("/api/posts/{post_id}/explain", tags=["model"])
def explain(post_id: int, db=Depends(get_db)):
    """Головні чинники рішення (LIME), кешуються за хешем тексту."""
    r = _record_by_post(db, post_id)
    cached = db.get(Explanation, r.content_hash)
    if cached:
        return cached.data
    try:
        resp = httpx.post(f"{ML_URL}/explain", json={"text": r.text}, timeout=60)
        resp.raise_for_status()
    except httpx.HTTPError as e:
        raise HTTPException(502, f"ML-сервіс недоступний: {e.__class__.__name__}")
    data = resp.json()
    db.add(Explanation(content_hash=r.content_hash, data=data))
    db.commit()
    return data


@app.get("/api/audit", tags=["audit"])
def audit(model: str | None = None, chain=Depends(get_chain)):
    """Історія рішень з подій DecisionRecorded і DecisionOverturned, статистика моделей з контракту."""
    if not chain:
        raise HTTPException(503, "ланцюг не налаштовано")
    rows = chain.decisions()
    if model:
        rows = [r for r in rows if r["modelId"].lower() == model.lower()]
    return {"decisions": rows[::-1], "models": chain.models()}


@app.get("/api/models", tags=["model"])
def models():
    """Картка поточної моделі."""
    c = card()
    if not c:
        raise HTTPException(404, "картку моделі не знайдено")
    return c


@app.get("/api/drift", tags=["model"])
def drift(window: int = Query(50, ge=10, le=1000), chain=Depends(get_chain)):
    """PSI розподілу оцінок останніх рішень проти тестової вибірки."""
    ref = MODEL_DIR / "reference_scores.json"
    if not chain or not ref.exists():
        raise HTTPException(503, "немає ланцюга або еталонного розподілу")
    c = card()
    scores = [r["scoreBps"] / 10000 for r in chain.decisions() if c and r["modelId"].lower() == c["modelId"].lower()]
    return drift_report(json.loads(ref.read_text()), scores, window)


@app.get("/api/oracle/log", tags=["audit"])
def oracle_log(limit: int = Query(50, ge=1, le=500), db=Depends(get_db)):
    """Журнал операцій оракула."""
    rows = db.scalars(select(OracleLog).order_by(OracleLog.id.desc()).limit(limit)).all()
    return [{"postId": l.post_id, "action": l.action, "tx": l.tx_hash, "detail": l.detail, "at": l.at.isoformat()} for l in rows]


if FRONT.exists():
    app.mount("/static", StaticFiles(directory=FRONT), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONT / "index.html")

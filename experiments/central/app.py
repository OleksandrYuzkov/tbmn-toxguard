"""Централізований варіант ToxGuard для порівняння в ЛР4: той самий головний сценарій, але сервер + SQLite, без ланцюга.

Рішення моделі, апеляції і голоси журі - рядки в БД, яким довіряють лише тому, що їх записав сервер.
uvicorn experiments.central.app:app --port 8010
"""
import os
import sqlite3
import threading
import time
import uuid

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

DB = os.getenv("CENTRAL_DB", "experiments/results/central.db")
ML = os.getenv("ML_SERVICE_URL", "http://127.0.0.1:8001")
QUORUM = 3

app = FastAPI(title="ToxGuard centralized")
lock = threading.Lock()
ml = httpx.Client(timeout=30)


def db():
    con = sqlite3.connect(DB, check_same_thread=False, isolation_level=None)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, author TEXT, text TEXT, state TEXT, score REAL, created REAL);
    CREATE TABLE IF NOT EXISTS appeals(id INTEGER PRIMARY KEY, post INTEGER, state TEXT);
    CREATE TABLE IF NOT EXISTS votes(appeal INTEGER, juror TEXT, restore INTEGER, PRIMARY KEY(appeal, juror));
    """)
    return con


con = db()


class PostIn(BaseModel):
    text: str
    author: str


class VoteIn(BaseModel):
    juror: str
    restore: bool


@app.post("/posts")
def create(p: PostIn):
    res = ml.post(f"{ML}/predict", json={"text": p.text}).raise_for_status().json()
    score = res["scoreBps"] / 10000
    state = "Hidden" if res["toxic"] else "Published"
    with lock:
        cur = con.execute("INSERT INTO posts(author, text, state, score, created) VALUES (?,?,?,?,?)",
                          (p.author, p.text, state, score, time.time()))
    return {"id": cur.lastrowid, "state": state, "score": score}


@app.get("/posts/{pid}")
def get(pid: int):
    r = con.execute("SELECT id, author, text, state, score FROM posts WHERE id=?", (pid,)).fetchone()
    if not r:
        raise HTTPException(404)
    return dict(zip(("id", "author", "text", "state", "score"), r))


@app.post("/posts/{pid}/appeal")
def appeal(pid: int):
    with lock:
        if con.execute("SELECT state FROM posts WHERE id=?", (pid,)).fetchone()[0] != "Hidden":
            raise HTTPException(409, "not hidden")
        cur = con.execute("INSERT INTO appeals(post, state) VALUES (?, 'Open')", (pid,))
        con.execute("UPDATE posts SET state='UnderAppeal' WHERE id=?", (pid,))
    return {"id": cur.lastrowid}


@app.post("/appeals/{aid}/vote")
def vote(aid: int, v: VoteIn):
    with lock:
        con.execute("INSERT INTO votes VALUES (?,?,?)", (aid, v.juror, int(v.restore)))
    return {"ok": True}


@app.post("/appeals/{aid}/resolve")
def resolve(aid: int):
    with lock:
        votes = [r[0] for r in con.execute("SELECT restore FROM votes WHERE appeal=?", (aid,))]
        r, u = sum(votes), len(votes) - sum(votes)
        restored = r + u >= QUORUM and r > u
        post = con.execute("SELECT post FROM appeals WHERE id=?", (aid,)).fetchone()[0]
        con.execute("UPDATE appeals SET state=? WHERE id=?", ("Restored" if restored else "Upheld", aid))
        con.execute("UPDATE posts SET state=? WHERE id=?", ("Restored" if restored else "HiddenFinal", post))
    return {"restored": restored, "votes": [r, u]}


@app.get("/audit")
def audit():
    rows = con.execute("SELECT state, count(*) FROM posts GROUP BY state").fetchall()
    return dict(rows)

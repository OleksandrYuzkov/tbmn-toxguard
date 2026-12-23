"""ЛР4: порівняння з централізованим варіантом (сервер + SQLite) за тим самим сценарієм.

python -m experiments.central_exp   # піднімає experiments/central/app.py на :8010 і міряє сценарій, навантаження, підміну
"""
import os
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from experiments.common import RESULTS, ROOT, repeat, save, stats

URL = "http://127.0.0.1:8010"
DB = RESULTS / "central.db"
TEXT = "The word idiot originally meant a private person in ancient Greek."


def start():
    if DB.exists():
        DB.unlink()
    env = {**os.environ, "CENTRAL_DB": str(DB), "ML_SERVICE_URL": "http://127.0.0.1:8001"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "experiments.central.app:app", "--port", "8010", "--workers", "1"],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            httpx.get(f"{URL}/audit")
            return proc
        except httpx.HTTPError:
            time.sleep(0.5)
    raise RuntimeError("central не стартував")


def scenario(http):
    def run(k):
        steps = []

        def step(label, fn):
            t0 = time.perf_counter()
            r = fn()
            steps.append({"step": label, "s": time.perf_counter() - t0})
            return r

        p = step("публікація + модель", lambda: http.post(f"{URL}/posts", json={"text": f"{TEXT} {k}", "author": "a"}).json())
        a = step("апеляція", lambda: http.post(f"{URL}/posts/{p['id']}/appeal").json())
        for j, v in (("j1", True), ("j2", True), ("j3", False)):
            step("голос", lambda: http.post(f"{URL}/appeals/{a['id']}/vote", json={"juror": j, "restore": v}).json())
        r = step("завершення", lambda: http.post(f"{URL}/appeals/{a['id']}/resolve").json())
        total = sum(s["s"] for s in steps)
        print("central scenario", k, r, round(total, 3), flush=True)
        return {"steps": steps, "active_s": total, "restored": r["restored"]}
    runs = repeat(run, 5, "central scenario")
    return {"runs": runs, "active": stats([r["active_s"] for r in runs])}


def load(levels=(10, 50, 100, 200)):
    out = {}
    for n in levels:
        def run(k):
            http = httpx.Client(timeout=120, limits=httpx.Limits(max_connections=n + 10))
            barrier = threading.Barrier(n)

            def user(i):
                barrier.wait()
                t0 = time.perf_counter()
                http.post(f"{URL}/posts", json={"text": f"load {n} {k} {i} you idiot", "author": f"u{i}"}).raise_for_status()
                return time.perf_counter() - t0

            t0 = time.perf_counter()
            with ThreadPoolExecutor(n) as ex:
                lat = list(ex.map(user, range(n)))
            wall = time.perf_counter() - t0
            print("central load", n, k, round(n / wall, 2), flush=True)
            return {"users": n, "wall_s": wall, "decisions_per_s": n / wall, "end_to_end": stats(lat)}
        out[n] = repeat(run, 5, f"central load {n}")
    return out


def tamper(http):
    """Адміністратор БД міняє рішення моделі заднім числом. Чи може це хтось помітити?"""
    p = http.post(f"{URL}/posts", json={"text": "You are a stupid idiot.", "author": "a"}).json()
    before = http.get(f"{URL}/posts/{p['id']}").json()
    con = sqlite3.connect(DB)
    con.execute("UPDATE posts SET state='Published', score=0.01 WHERE id=?", (p["id"],))
    con.commit()
    con.close()
    after = http.get(f"{URL}/posts/{p['id']}").json()
    return {"before": {k: before[k] for k in ("state", "score")}, "after": {k: after[k] for k in ("state", "score")},
            "detectable_by_user": False,
            "why": "у БД немає незалежної копії рішення: стан і оцінка просто перезаписані, журнал теж належить оператору"}


def loc(paths):
    n = 0
    for p in paths:
        for f in (Path(ROOT / p).rglob("*") if (ROOT / p).is_dir() else [ROOT / p]):
            if f.suffix in (".py", ".js", ".sol", ".html", ".css") and "node_modules" not in f.parts and "artifacts" not in f.parts \
                    and "cache" not in f.parts and "test" not in f.parts and "gas" not in f.parts:
                n += sum(1 for line in f.read_text(encoding="utf-8", errors="ignore").splitlines() if line.strip())
    return n


def main():
    proc = start()
    try:
        http = httpx.Client(timeout=60)
        out = {"scenario": scenario(http), "load": load(), "tamper": tamper(http)}
    finally:
        proc.terminate()
    out["maintenance"] = {
        "central": {"services": 2, "loc": loc(["experiments/central/app.py", "ml/service"]), "languages": ["Python"]},
        "toxguard": {"services": 6, "loc": loc(["contracts/contracts", "contracts/scripts", "oracle", "api", "common", "frontend", "ml/service"]),
                     "languages": ["Solidity", "Python", "JavaScript"]},
    }
    save("central", out)


if __name__ == "__main__":
    main()

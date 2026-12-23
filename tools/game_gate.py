"""Ставить ML-експерименти на паузу, поки запущена гра зі Steam, і відновлює їх після закриття гри."""
import sys
import time

import psutil

MARK = sys.argv[1] if len(sys.argv) > 1 else "experiments.ml_exp"
GAME_DIRS = ("steamapps\\common", "epic games", "riot games")


def game_running():
    for p in psutil.process_iter(["exe", "name"]):
        exe = (p.info["exe"] or "").lower()
        if any(d in exe for d in GAME_DIRS) and "steamwebhelper" not in exe:
            return p.info["name"]
    return None


def jobs():
    out = []
    for p in psutil.process_iter(["cmdline", "name"]):
        if p.info["name"] and p.info["name"].lower().startswith("python") and MARK in " ".join(p.info["cmdline"] or []):
            out.append(p)
    return out


paused = set()
while True:
    g = game_running()
    for p in jobs():
        try:
            if g and p.pid not in paused:
                p.suspend()
                paused.add(p.pid)
                print(time.strftime("%H:%M:%S"), "пауза", p.pid, "гра", g, flush=True)
            elif not g and p.pid in paused:
                for _ in range(10):
                    p.resume()
                    if p.status() != psutil.STATUS_STOPPED:
                        break
                    time.sleep(0.2)
                paused.discard(p.pid)
                print(time.strftime("%H:%M:%S"), "продовжено", p.pid, flush=True)
        except psutil.NoSuchProcess:
            paused.discard(p.pid)
    time.sleep(15)

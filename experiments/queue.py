"""Черга вимірювань на стенді: чекає кінця ML-експериментів і гри, перезбирає стенд з новим контрактом і запускає все по черзі."""
import os
import subprocess
import sys
import time

import httpx
import psutil

from experiments.common import game_running

ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}
STEPS = [
    ("gas", ["npx", "hardhat", "run", "scripts/exp-gas.js"], "contracts"),
    ("scenario_js", ["npx", "hardhat", "run", "scripts/scenario.js", "--network", "localhost"], "contracts"),
    ("cost", ["node", "scripts/exp-cost.js"], "contracts"),
    ("attacks", [sys.executable, "-m", "experiments.security_exp", "attacks"], "."),
    ("latency", [sys.executable, "-m", "experiments.chain_exp", "latency"], "."),
    ("scenario", [sys.executable, "-m", "experiments.chain_exp", "scenario"], "."),
    ("load", [sys.executable, "-m", "experiments.chain_exp", "load"], "."),
    ("central", [sys.executable, "-m", "experiments.central_exp"], "."),
    ("micro", [sys.executable, "-m", "experiments.chain_exp", "micro"], "."),
]


def ml_running():
    return any("experiments.ml_exp" in (p.info["cmdline"] or []) for p in psutil.process_iter(["cmdline"]) if p.pid != os.getpid())


def idle():
    while ml_running() or game_running():
        time.sleep(30)
    time.sleep(10)
    return not (ml_running() or game_running())


def stand_up(f):
    subprocess.run(["docker", "compose", "down", "-v"], check=True, stdout=f, stderr=subprocess.STDOUT)
    subprocess.run(["docker", "compose", "up", "--build", "-d"], check=True, stdout=f, stderr=subprocess.STDOUT)
    for _ in range(120):
        try:
            if httpx.get("http://127.0.0.1:8000/api/config", timeout=5).status_code == 200:
                time.sleep(20)
                return
        except httpx.HTTPError:
            pass
        time.sleep(5)
    raise SystemExit("стенд не піднявся")


while not idle():
    pass
with open("experiments/results/stand_reset_log.txt", "w", encoding="utf-8") as f:
    stand_up(f)
print("стенд", time.strftime("%H:%M:%S"), flush=True)
for name, cmd, cwd in STEPS:
    while not idle():
        pass
    with open(f"experiments/results/{name}_log.txt", "w", encoding="utf-8") as f:
        r = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, env=ENV, shell=os.name == "nt" and cmd[0] in ("npx", "node"))
    print(name, r.returncode, time.strftime("%H:%M:%S"), flush=True)

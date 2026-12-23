"""Доступ до контрактів через web3.py: ABI з артефактів Hardhat, адреси з deployments."""
import json
import os
from functools import lru_cache
from pathlib import Path

from eth_utils import keccak
from web3 import Web3

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = Path(os.getenv("CONTRACTS_DIR", ROOT / "contracts"))
STATES = ["None", "Pending", "Published", "Hidden", "UnderAppeal", "Restored", "HiddenFinal"]
APPEAL_STATES = ["None", "Open", "Restored", "Upheld"]
LABELS = ["toxic", "severe_toxic", "obscene", "threat", "insult", "identity_hate"]


def content_hash(salt: str, text: str) -> str:
    """keccak256(abi.encodePacked(bytes32 salt, string text)), як у PostRegistry.verifyContent."""
    return "0x" + keccak(bytes.fromhex(salt[2:]) + text.encode("utf-8")).hex()


def storage_ref(record_id: str) -> str:
    """Те саме, що ethers.id(uuid): keccak256 від рядка ідентифікатора."""
    return "0x" + keccak(text=record_id).hex()


def abi(name):
    art = CONTRACTS / "artifacts" / "contracts" / f"{name}.sol" / f"{name}.json"
    return json.loads(art.read_text(encoding="utf-8"))["abi"]


class Chain:
    def __init__(self, rpc_url, deployment_file):
        self.w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 20}))
        self.deployment = json.loads(Path(deployment_file).read_text(encoding="utf-8"))
        d = self.deployment
        self.registry = self.w3.eth.contract(address=d["PostRegistry"], abi=abi("PostRegistry"))
        self.engine = self.w3.eth.contract(address=d["ModerationEngine"], abi=abi("ModerationEngine"))
        self.court = self.w3.eth.contract(address=d["AppealCourt"], abi=abi("AppealCourt"))
        self.start_block = int(d.get("startBlock", 0))

    @property
    def chain_id(self):
        return int(self.deployment["chainId"])

    def get_post(self, post_id):
        author, created, hidden, state, chash = self.registry.functions.getPost(post_id).call()
        return {"postId": post_id, "author": author, "createdAt": created, "hiddenAt": hidden,
                "state": STATES[state], "contentHash": "0x" + chash.hex()}

    def verify_content(self, post_id, salt, text):
        return self.registry.functions.verifyContent(post_id, bytes.fromhex(salt[2:]), text).call()

    def get_decision(self, post_id):
        try:
            d = self.engine.functions.getDecision(post_id).call()
        except Exception:
            return None
        model_id, input_hash, score, labels, toxic, overturned, decided_at, oracle = d
        return {"modelId": "0x" + model_id.hex(), "inputHash": "0x" + input_hash.hex(), "scoreBps": score,
                "labels": [LABELS[i] for i in range(6) if labels >> i & 1], "labelMask": labels, "toxic": toxic,
                "overturned": overturned, "decidedAt": decided_at, "oracle": oracle}

    def logs(self, event, from_block=None, to_block="latest", **filters):
        return event.get_logs(from_block=self.start_block if from_block is None else from_block, to_block=to_block,
                              argument_filters=filters or None)

    def decisions(self):
        rows = []
        times = {}
        for ev in self.logs(self.engine.events.DecisionRecorded):
            a = ev["args"]
            b = ev["blockNumber"]
            if b not in times:
                times[b] = self.w3.eth.get_block(b)["timestamp"]
            rows.append({"postId": a["postId"], "modelId": "0x" + a["modelId"].hex(), "inputHash": "0x" + a["inputHash"].hex(),
                         "scoreBps": a["scoreBps"], "labels": [LABELS[i] for i in range(6) if a["labels"] >> i & 1],
                         "toxic": a["toxic"], "oracle": a["oracle"], "tx": "0x" + ev["transactionHash"].hex().removeprefix("0x"),
                         "block": b, "time": times[b], "overturned": False})
        over = {ev["args"]["postId"] for ev in self.logs(self.engine.events.DecisionOverturned)}
        for r in rows:
            r["overturned"] = r["postId"] in over
        return rows

    def models(self):
        out = []
        for ev in self.logs(self.engine.events.ModelRegistered):
            mid = ev["args"]["modelId"]
            thr, active, n, hidden, over, reg = self.engine.functions.models(mid).call()
            out.append({"modelId": "0x" + mid.hex(), "thresholdBps": thr, "active": active, "decisions": n, "hidden": hidden,
                        "overturned": over, "registeredAt": reg, "cardRef": ev["args"]["cardRef"]})
        return out

    def decision_tx(self, post_id):
        ev = self.logs(self.engine.events.DecisionRecorded, postId=post_id)
        return ("0x" + ev[-1]["transactionHash"].hex().removeprefix("0x")) if ev else None

    def appeal_of(self, post_id):
        aid = self.court.functions.appealOfPost(post_id).call()
        if not aid:
            return None
        a = self.court.functions.getAppeal(aid).call()
        return {"appealId": aid, "state": APPEAL_STATES[a[-1]] if isinstance(a[-1], int) else str(a[-1])}


@lru_cache
def from_env():
    rpc = os.getenv("RPC_URL")
    dep = os.getenv("DEPLOYMENT_FILE")
    if not rpc or not dep or not Path(dep).exists():
        return None
    return Chain(rpc, dep)

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="toxguard_"), "test.db").replace("\\", "/")
os.environ.pop("RPC_URL", None)

import pytest
from fastapi.testclient import TestClient

from api.app import main
from common import chain as chainmod

from tests.helpers import AUTHOR


class FakeChain:
    """Ланцюг у пам'яті з тими ж методами, що й common.chain.Chain."""

    chain_id = 31337
    deployment = {"network": "localhost", "chainId": 31337, "PostRegistry": "0x1", "ModerationEngine": "0x2",
                  "AppealCourt": "0x3", "params": {}}

    def __init__(self):
        self.posts = {}
        self.decs = {}

    def add(self, post_id, author, chash, state="Pending"):
        self.posts[post_id] = {"postId": post_id, "author": author, "createdAt": 1, "hiddenAt": 0, "state": state,
                               "contentHash": chash}

    def get_post(self, post_id):
        if post_id not in self.posts:
            raise ValueError("UnknownPost")
        return self.posts[post_id]

    def verify_content(self, post_id, salt, text):
        return chainmod.content_hash(salt, text) == self.posts[post_id]["contentHash"]

    def get_decision(self, post_id):
        return self.decs.get(post_id)

    def decision_tx(self, post_id):
        return "0x" + "cd" * 32 if post_id in self.decs else None

    def appeal_of(self, post_id):
        return None

    def decisions(self):
        return [{"postId": k, "modelId": v["modelId"], "scoreBps": v["scoreBps"], "tx": "0x" + "cd" * 32} for k, v in self.decs.items()]

    def models(self):
        return [{"modelId": "0x" + "11" * 32, "decisions": len(self.decs)}]


@pytest.fixture
def fake():
    return FakeChain()


@pytest.fixture
def client(fake):
    main.app.dependency_overrides[main.get_chain] = lambda: fake
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.fixture
def offline():
    main.app.dependency_overrides[main.get_chain] = lambda: None
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()



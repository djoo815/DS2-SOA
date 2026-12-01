import pytest
from django.core.management import call_command
from eth_account import Account
from rest_framework.test import APIClient
from web3 import EthereumTesterProvider, Web3

from contracts.web3_zk_client import deploy_ledger

PASSWORD = "Demo@2026!"


@pytest.fixture(autouse=True)
def _isolated_media_and_graph(settings, tmp_path, monkeypatch):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # fast tests only
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.N8N_WEBHOOK_URL = ""
    import agent.langgraph_agent as agent

    monkeypatch.setattr(agent, "_GRAPH", None)  # fresh checkpointer per test
    yield
    pool = getattr(getattr(agent._GRAPH, "checkpointer", None), "conn", None)
    if hasattr(pool, "close"):  # PostgresSaver connection pool
        pool.close()


@pytest.fixture
def demo(db):
    call_command("seed_demo", verbosity=0)


@pytest.fixture
def token(client):
    def _token(username):
        res = client.post("/api/auth/login/", {"username": username, "password": PASSWORD})
        assert res.status_code == 200, res.content
        return res.json()["access"]
    return _token


@pytest.fixture
def api(token):
    def _api(username=None):
        c = APIClient()
        if username:
            c.credentials(HTTP_AUTHORIZATION=f"Bearer {token(username)}")
        return c
    return _api


@pytest.fixture
def chain(settings, monkeypatch):
    """In-memory EVM with TuniSovereignLedger deployed; the agent and verify endpoint use it."""
    import agent.langgraph_agent as agent

    w3 = Web3(EthereumTesterProvider())
    acct = Account.create()
    w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": acct.address, "value": w3.to_wei(10, "ether")})
    settings.AGENT_PRIVATE_KEY = "0x" + acct.key.hex().removeprefix("0x")
    settings.CONTRACT_ADDRESS = deploy_ledger(w3, settings.AGENT_PRIVATE_KEY)
    monkeypatch.setattr(agent, "_get_web3", lambda: w3)
    return w3


@pytest.fixture
def n8n_events(settings, monkeypatch):
    """Captures outbound n8n webhooks instead of sending them."""
    import backend.tunisovereign_core.notifications as notifications

    events = []
    settings.N8N_WEBHOOK_URL = "http://n8n.test/webhook/tuniskill-event"
    monkeypatch.setattr(notifications.requests, "post", lambda url, json, timeout: events.append(json))
    return events

import os
import shutil
import socket
import subprocess
import time

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient
from web3 import Web3

from contracts.web3_zk_client import deploy_ledger

PASSWORD = "Demo@2026!"
ANVIL_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"  # Anvil's public test account #0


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


@pytest.fixture(scope="session")
def anvil():
    """A private Foundry Anvil node for the test session (blockchain tests are skipped without it)."""
    binary = os.getenv("ANVIL_BIN") or shutil.which("anvil")
    if not binary:
        pytest.skip("Foundry Anvil not found: put anvil on PATH or set ANVIL_BIN in .env")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen([binary, "--port", str(port), "--silent"])
    w3 = Web3(Web3.HTTPProvider(f"http://127.0.0.1:{port}"))
    for _ in range(50):
        if w3.is_connected():
            break
        time.sleep(0.2)
    yield w3
    proc.terminate()
    proc.wait()


@pytest.fixture
def chain(anvil, settings, monkeypatch):
    """A freshly deployed TuniSovereignLedger; the agent and the verify endpoint use it."""
    import agent.langgraph_agent as agent

    settings.AGENT_PRIVATE_KEY = ANVIL_KEY
    settings.CONTRACT_ADDRESS = deploy_ledger(anvil, ANVIL_KEY)
    monkeypatch.setattr(agent, "_get_web3", lambda: anvil)
    return anvil


@pytest.fixture
def n8n_events(settings, monkeypatch):
    """Captures outbound n8n webhooks instead of sending them."""
    import backend.tunisovereign_core.notifications as notifications

    events = []
    settings.N8N_WEBHOOK_URL = "http://n8n.test/webhook/tuniskill-event"
    monkeypatch.setattr(notifications.requests, "post", lambda url, json, timeout: events.append(json))
    return events

"""Strawberry GraphQL gateway: nested query, JWT protection and DataLoader N+1 prevention."""
import json

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from backend.tunisovereign_core.models import (
    AgentLoopExecution, AnomalyAndForecastEvent, OnChainZKReceipt, StudentProject, University,
)

pytestmark = pytest.mark.django_db

QUERY = """{ universities { name governorate projects { projectCode ownerUsername
  anomalies { anomalyType severity } agentExecutions { threadId status zkReceipt { txHash } } } } }"""


def _post(client, query, token=None):
    headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
    return client.post("/graphql/", json.dumps({"query": query}), content_type="application/json", **headers)


def _add_activity():
    for i, project in enumerate(StudentProject.objects.all()):
        AnomalyAndForecastEvent.objects.create(project=project, anomaly_type="PLAGIARISM", severity="CRITICAL",
                                               isolation_forest_score=0.7)
        execution = AgentLoopExecution.objects.create(project=project, thread_id=f"t-{i}", trigger_source="DARJA_TEXT",
                                                      status="CREDENTIAL_MINTED")
        OnChainZKReceipt.objects.create(agent_execution=execution, zk_commitment_hash=f"0x{i:064x}",
                                        tx_hash=f"0x{i + 100:064x}", block_number=i, issuer_did="did:i", subject_did="did:s")


def test_requires_jwt(demo, client):
    body = _post(client, QUERY).json()
    assert body["data"] is None and "Authentication required" in body["errors"][0]["message"]


def test_nested_query_returns_the_whole_graph(demo, client, token):
    _add_activity()
    data = _post(client, QUERY, token("admin")).json()["data"]["universities"]
    tunis = next(u for u in data if u["name"] == "ISG Tunis")
    assert [p["projectCode"] for p in tunis["projects"]] == ["PRJ-TUN-001", "PRJ-TUN-002"]
    first = tunis["projects"][0]
    assert first["anomalies"][0]["severity"] == "CRITICAL"
    assert first["agentExecutions"][0]["zkReceipt"]["txHash"].startswith("0x")


def test_dataloader_keeps_query_count_constant(demo, client, token):
    """5 universities x 6 projects x executions x receipts in a constant number of SQL queries."""
    _add_activity()
    jwt = token("admin")
    with CaptureQueriesContext(connection) as small:
        _post(client, QUERY, jwt)
    # double the data: more universities, projects, executions
    for n in range(5):
        uni = University.objects.create(name=f"Extra {n}", governorate="Kairouan")
        owner = StudentProject.objects.first().owner
        StudentProject.objects.create(university=uni, owner=owner, project_code=f"PRJ-EXT-{n:03d}", title="x")
    for i, p in enumerate(StudentProject.objects.filter(project_code__startswith="PRJ-EXT")):
        AgentLoopExecution.objects.create(project=p, thread_id=f"x-{i}", trigger_source="DARJA_TEXT")
    with CaptureQueriesContext(connection) as big:
        _post(client, QUERY, jwt)
    # 1 auth + universities + projects + anomalies + executions + receipts
    assert 4 <= len(small) == len(big) <= 6, [q["sql"][:80] for q in big.captured_queries]


def test_governorate_filter(demo, client, token):
    data = _post(client, '{ universities(governorate: "Sfax") { name } }', token("amira")).json()["data"]
    assert data == {"universities": [{"name": "FSEG Sfax"}]}

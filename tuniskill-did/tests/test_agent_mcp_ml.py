"""
LangGraph agent (cycle, interrupts, checkpointing, LLM), FastMCP server over the real MCP protocol,
ML engine metrics, public credential verification and the WebSocket live feed.
"""
import io
import zipfile

import pytest
from channels.testing import WebsocketCommunicator
from langchain_core.language_models.fake_chat_models import FakeListChatModel

import agent.langgraph_agent as agent_module
from agent.langgraph_agent import build_graph, call_mcp
from backend.tunisovereign_core.ml_anomaly import TunisianTelemetryAnomalyEngine, forecast_next, rolling_zscore
from backend.tunisovereign_core.models import AgentLoopExecution, EvaluationReading, OnChainZKReceipt, StudentProject

TX = pytest.mark.django_db(transaction=True)  # the MCP subprocess must see committed data


def _give_test_results(code, value=92.0):
    project = StudentProject.objects.get(project_code=code)
    EvaluationReading.objects.create(project=project, timestamp="2026-12-05T21:00:00+01:00",
                                     metric_type="TEST_PASS", value=value)


# ------------------------------------------------------------------ MCP protocol
@TX
def test_mcp_server_exposes_resources_tools_and_prompt(demo):
    policy, market, gap, eligible, refused, prompt = call_mcp([
        ("resource", "skillgraph://university/ISG%20Tunis/credential-policy"),
        ("resource", "skillgraph://market/EU/competencies"),
        ("tool", "align_competencies_with_job_market", {"student_skills": ["Django", "REST APIs"], "region": "EU"}),
        ("tool", "compute_credential_eligibility",
         {"test_pass_pct": 92, "security_findings": 0, "max_similarity_pct": 10, "threshold": 85}),
        ("tool", "compute_credential_eligibility",
         {"test_pass_pct": 70, "security_findings": 2, "max_similarity_pct": 91, "threshold": 85}),
        ("prompt", "socratic_oral_defense_prompt", {"audit_summary": "{}", "missing_skills": "Docker"}),
    ])
    assert policy["min_test_pass_pct"] == 85.0 and policy["governorate"] == "Tunis"
    assert market["Docker"] == 0.62
    assert gap["missing_skills"][0] == "Docker" and "Django" in gap["matched_skills"]
    assert eligible["eligible"] is True
    assert refused["eligible"] is False and len(refused["reasons"]) == 3
    assert "Docker" in prompt and "3 Socratic" in prompt


# ------------------------------------------------------------------ graph structure
def test_graph_has_the_self_correction_cycle_and_human_gates():
    graph = build_graph().compile()
    edges = {(e.source, e.target) for e in graph.get_graph().edges}
    assert ("await_resubmission", "code_audit") in edges  # cycle
    assert {("market_alignment", "request_resubmission"), ("market_alignment", "socratic_questions"),
            ("mentor_gate", "mint_credential"), ("mentor_gate", "reject")} <= edges


# ------------------------------------------------------------------ full agent flows
@TX
def test_clean_project_flow_mentor_approves_and_credential_is_minted_on_chain(demo, chain, api, n8n_events):
    _give_test_results("PRJ-TUN-001", 92.0)
    res = api("amira").post("/api/v1/darja-intent/", {
        "project_code": "PRJ-TUN-001",
        "text": "3malt projet Django, n7eb na3ref chnowa ynaqesni bech nekhdem f Europe",
    })
    assert res.status_code == 201, res.content
    run = res.json()
    assert run["status"] == "AWAITING_MENTOR"
    assert run["parsed_intent_json"]["target_market"] == "EU"
    assert len(run["socratic_questions"]) == 3
    assert "align_competencies_with_job_market" in run["mcp_tools_invoked"]
    assert [s["node"] for s in run["node_trace"]] == [
        "intake", "code_audit", "ml_verification", "market_alignment", "socratic_questions"]

    url = f"/api/v1/agent-executions/{run['thread_id']}/resume/"
    assert api("amira").post(url, {"approved": True}).status_code == 403  # students cannot approve themselves
    assert api("mentor_tunis").post(url, {}).status_code == 400
    approved = api("mentor_tunis").post(url, {"approved": True, "comment": "Bonne défense"})
    assert approved.status_code == 200, approved.content
    body = approved.json()
    assert body["status"] == "CREDENTIAL_MINTED"
    receipt = body["zk_receipt"]
    assert receipt["subject_did"].endswith("0x70997970C51812dc3A010C7d01b50e0d17dc79C8")
    assert StudentProject.objects.get(project_code="PRJ-TUN-001").is_credential_active
    assert "CREDENTIAL_MINTED" in {e["event"] for e in n8n_events}
    assert api("mentor_tunis").post(url, {"approved": True}).status_code == 409  # nothing left to resume

    # An employer (no account) verifies the VC against the blockchain...
    vc = receipt["verifiable_credential"]
    check = api().post("/api/v1/credentials/verify/", {"verifiable_credential": vc}, format="json").json()
    assert check["valid"] is True and check["on_chain"]["university"] == "ISG Tunis"
    # ...and a tampered score is detected.
    vc["credentialSubject"]["score"] = 99
    forged = api().post("/api/v1/credentials/verify/", {"verifiable_credential": vc}, format="json").json()
    assert forged["valid"] is False and forged["commitment_matches"] is False
    # Nothing personal is stored on-chain: only commitment, university, thread id and scores.
    assert "amira" not in str(check["on_chain"]).lower()


@TX
def test_leaky_project_self_correction_loop_then_success(demo, chain, api, settings):
    _give_test_results("PRJ-TUN-002", 90.0)
    first = api("youssef").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-002", "text": "chouf projet mte3i"})
    run = first.json()
    assert run["status"] == "AWAITING_RESUBMISSION"
    assert "Resubmission requested" in run["final_recommendation"]
    assert api("youssef").post("/api/v1/darja-intent/",
                               {"project_code": "PRJ-TUN-002", "text": "chouf"}).status_code == 409

    # Student fixes the code and uploads a new archive, then resumes the SAME thread.
    project = StudentProject.objects.get(project_code="PRJ-TUN-002")
    fixed = io.BytesIO()
    with zipfile.ZipFile(fixed, "w") as zf:
        zf.writestr("db.py", "import os\nimport sqlite3\n\nDB_PASSWORD = os.environ['DB_PASSWORD']\n\n"
                             "def find_customer(cursor, name):\n"
                             "    cursor.execute('SELECT * FROM customers WHERE name = ?', [name])\n"
                             "    return cursor.fetchall()\n")
    fixed.name = "fixed.zip"
    fixed.seek(0)
    patch = api("youssef").patch(f"/api/v1/projects/{project.id}/", {"source_archive": fixed}, format="multipart")
    assert patch.status_code == 200, patch.content
    url = f"/api/v1/agent-executions/{run['thread_id']}/resume/"
    assert api("youssef").post(url, {}).status_code == 400
    resumed = api("youssef").post(url, {"resubmitted": True}).json()
    assert resumed["status"] == "AWAITING_MENTOR"
    nodes = [s["node"] for s in resumed["node_trace"]]
    assert nodes.count("code_audit") == 2 and "await_resubmission" in nodes  # went around the cycle


@TX
def test_mentor_rejection_ends_the_run(demo, chain, api):
    _give_test_results("PRJ-TUN-001", 95.0)
    run = api("amira").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-001", "text": "chahada"}).json()
    done = api("mentor_tunis").post(f"/api/v1/agent-executions/{run['thread_id']}/resume/",
                                    {"approved": False, "comment": "Défense insuffisante"}).json()
    assert done["status"] == "REJECTED" and "Défense insuffisante" in done["final_recommendation"]
    assert OnChainZKReceipt.objects.count() == 0


@TX
def test_max_attempts_leads_to_rejection(demo, chain, api, settings):
    settings.AGENT_MAX_ATTEMPTS = 1
    _give_test_results("PRJ-TUN-002", 90.0)
    run = api("youssef").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-002", "text": "audit"}).json()
    assert run["status"] == "REJECTED" and "Maximum attempts" in run["final_recommendation"]


@TX
def test_mentor_from_another_university_cannot_see_the_run(demo, chain, api):
    _give_test_results("PRJ-TUN-001", 92.0)
    run = api("amira").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-001", "text": "audit"}).json()
    res = api("mentor_sfax").post(f"/api/v1/agent-executions/{run['thread_id']}/resume/", {"approved": True})
    assert res.status_code == 404


@TX
def test_llm_generates_socratic_questions_when_configured(demo, chain, api, monkeypatch):
    fake = FakeListChatModel(responses=["1. Pourquoi ce ViewSet ?\n2. Comment testes-tu apply_discount ?\n3. Et Docker ?"])
    monkeypatch.setattr(agent_module, "get_chat_model", lambda: fake)
    _give_test_results("PRJ-TUN-001", 92.0)
    run = api("amira").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-001", "text": "audit"}).json()
    assert run["socratic_questions"] == ["Pourquoi ce ViewSet ?", "Comment testes-tu apply_discount ?", "Et Docker ?"]
    assert run["node_trace"][-1]["llm"] == "FakeListChatModel"


@TX
def test_voice_note_is_transcribed_with_whisper(demo, chain, api, settings, monkeypatch):
    import backend.tunisovereign_core.api_rest as api_rest

    settings.GROQ_API_KEY = "test-key"
    monkeypatch.setattr(api_rest, "transcribe_darja", lambda f: "n7eb nchouf chnowa ynaqesni f Europe")
    monkeypatch.setattr(agent_module, "get_chat_model", lambda: None)
    _give_test_results("PRJ-TUN-001", 92.0)
    audio = io.BytesIO(b"fake-ogg")
    audio.name = "note.ogg"
    run = api("amira").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-001", "audio": audio},
                            format="multipart").json()
    assert run["trigger_source"] == "DARJA_VOICE" and run["parsed_intent_json"]["intent"] == "SKILL_GAP"


@TX
def test_checkpoint_survives_a_new_graph_instance(demo, chain, api):
    """The paused state lives in the checkpointer, not in Python objects: rebuilding the app keeps it."""
    _give_test_results("PRJ-TUN-001", 92.0)
    run = api("amira").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-001", "text": "audit"}).json()
    saver = agent_module.get_graph().checkpointer
    agent_module._GRAPH = build_graph().compile(checkpointer=saver)  # simulate a restart with the same store
    state = agent_module.get_graph().get_state({"configurable": {"thread_id": run["thread_id"]}})
    assert state.next == ("mentor_gate",)
    assert AgentLoopExecution.objects.get(thread_id=run["thread_id"]).status == "AWAITING_MENTOR"


# ------------------------------------------------------------------ ML engine
def test_ml_benchmark_precision_recall_f1():
    metrics = TunisianTelemetryAnomalyEngine().evaluate_benchmark()
    assert metrics["injected_anomalies"] == 24
    assert metrics["hybrid_detector"]["recall"] == 1.0
    assert metrics["hybrid_detector"]["f1_score"] >= 0.85


def test_zscore_ignores_learning_curve_but_catches_jumps():
    assert rolling_zscore([40, 48, 55, 61, 66, 70]) < 3
    assert rolling_zscore([40, 45, 48, 50, 30, 100]) > 3


def test_forecast_follows_trend_and_is_clipped():
    assert forecast_next([50, 60, 70]) == pytest.approx(80.0)
    assert forecast_next([90, 95, 100]) == 100.0


def test_engine_severity_rules():
    engine = TunisianTelemetryAnomalyEngine().fit_on_normal_simulation()
    normal = {"TEST_PASS": 85, "COMPLEXITY": 5, "AST_SIMILARITY": 15, "SECURITY": 0}
    assert engine.analyze(normal, [70, 75, 80, 85])["severity"] == "LOW"
    assert engine.analyze({**normal, "AST_SIMILARITY": 92}, [85])["anomaly_type"] == "PLAGIARISM"
    assert engine.analyze({**normal, "SECURITY": 2}, [85])["anomaly_type"] == "SECURITY_VULNERABILITY"


# ------------------------------------------------------------------ WebSocket live feed
@TX
def test_websocket_requires_token_and_receives_events(demo):
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer
    from rest_framework_simplejwt.tokens import AccessToken

    from backend.tunisovereign_core.models import StakeholderUser
    from backend.tunisovereign_core.notifications import LIVE_GROUP
    from config.asgi import application

    token = str(AccessToken.for_user(StakeholderUser.objects.get(username="admin")))

    async def scenario():
        rejected = WebsocketCommunicator(application, "/ws/live/?token=bad")
        assert (await rejected.connect())[0] is False
        ws = WebsocketCommunicator(application, f"/ws/live/?token={token}")
        assert (await ws.connect())[0] is True
        await get_channel_layer().group_send(LIVE_GROUP, {
            "type": "live.event", "event": "anomaly", "payload": {"project_code": "PRJ-TUN-002"}})
        message = await ws.receive_json_from(timeout=2)
        await ws.disconnect()
        return message

    assert async_to_sync(scenario)() == {"event": "anomaly", "payload": {"project_code": "PRJ-TUN-002"}}

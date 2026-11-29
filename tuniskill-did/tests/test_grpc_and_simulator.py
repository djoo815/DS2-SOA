"""gRPC binary ingestion (real in-process server + stub), HMAC verification, simulator realism."""
import grpc
import pytest
from django.conf import settings

from backend.tunisovereign_core.models import AgentLoopExecution, AnomalyAndForecastEvent, EvaluationReading
from grpc_service import tunisovereign_pb2 as pb2
from grpc_service import tunisovereign_pb2_grpc as pb2_grpc
from grpc_service.server import build_server
from simulator.tunisian_simulator import DEMO_PROJECTS, generate_evaluation_snapshots, snapshot_to_packets


@pytest.fixture
def stub():
    server, port = build_server(0)
    server.start()
    channel = grpc.insecure_channel(f"localhost:{port}")
    yield pb2_grpc.TelemetryIngestServiceStub(channel)
    channel.close()
    server.stop(0)


def _packets(snapshots, secret=None):
    for snap in snapshots:
        for p in snapshot_to_packets(snap, secret or settings.GRPC_HMAC_SECRET):
            yield pb2.TelemetryPacket(**p)


# ------------------------------------------------------------------ simulator
def test_simulator_is_reproducible_and_labels_injections():
    a = generate_evaluation_snapshots(n_snapshots=8, seed=1, inject={"PRJ-TUN-002": ("PLAGIARISM", 5)})
    b = generate_evaluation_snapshots(n_snapshots=8, seed=1, inject={"PRJ-TUN-002": ("PLAGIARISM", 5)})
    assert a == b
    labelled = [s for s in a if s["label"]]
    assert len(labelled) == 1 and labelled[0]["AST_SIMILARITY"] >= 85


def test_simulator_has_diurnal_peak_and_learning_curve():
    snaps = generate_evaluation_snapshots(n_snapshots=40, seed=3)
    evening = sum(1 for s in snaps if 18 <= s["timestamp"].hour <= 23)
    morning = sum(1 for s in snaps if 5 <= s["timestamp"].hour <= 10)
    assert evening > 2 * morning
    first = generate_evaluation_snapshots([DEMO_PROJECTS[0]], 20, seed=3)
    assert first[-1]["TEST_PASS"] > first[0]["TEST_PASS"] + 30
    assert all(x["timestamp"] <= y["timestamp"] for x, y in zip(first, first[1:]))


def test_suspicious_jump_injection_goes_from_low_to_100():
    snaps = generate_evaluation_snapshots([DEMO_PROJECTS[0]], 10, seed=4, inject={"PRJ-TUN-001": ("SUSPICIOUS_JUMP", 6)})
    assert snaps[5]["TEST_PASS"] <= 35 and snaps[6]["TEST_PASS"] == 100.0


# ------------------------------------------------------------------ gRPC
@pytest.mark.django_db(transaction=True)
def test_stream_stores_readings_without_anomaly(demo, stub):
    snaps = generate_evaluation_snapshots([DEMO_PROJECTS[0]], n_snapshots=6, seed=11)
    ack = stub.StreamTelemetry(_packets(snaps))
    assert ack.accepted_count == 24 and ack.anomaly_triggered is False
    assert EvaluationReading.objects.filter(project__project_code="PRJ-TUN-001", ingestion_protocol="gRPC").count() == 24


@pytest.mark.django_db(transaction=True)
def test_forged_and_unknown_packets_are_dropped(demo, stub):
    snaps = generate_evaluation_snapshots([DEMO_PROJECTS[0]], n_snapshots=2, seed=11)
    forged = list(_packets(snaps, secret="attacker-key"))
    unknown = [pb2.TelemetryPacket(**{**p, "node_code": "PRJ-XXX-000"}) for snap in snaps
               for p in snapshot_to_packets({**snap, "project_code": "PRJ-XXX-000"}, settings.GRPC_HMAC_SECRET)]
    ack = stub.StreamTelemetry(iter(forged + unknown))
    assert ack.accepted_count == 0
    assert EvaluationReading.objects.count() == 0


@pytest.mark.django_db(transaction=True)
def test_critical_plagiarism_creates_anomaly_and_starts_agent(demo, stub, n8n_events):
    project = next(p for p in DEMO_PROJECTS if p["project_code"] == "PRJ-SFX-001")
    snaps = generate_evaluation_snapshots([project], n_snapshots=6, seed=5, inject={"PRJ-SFX-001": ("PLAGIARISM", 4)})
    ack = stub.StreamTelemetry(_packets(snaps))
    assert ack.anomaly_triggered is True and ack.agent_thread_id
    event = AnomalyAndForecastEvent.objects.filter(project__project_code="PRJ-SFX-001", severity="CRITICAL").first()
    assert event.anomaly_type == "PLAGIARISM"
    execution = AgentLoopExecution.objects.get(thread_id=ack.agent_thread_id)
    assert execution.trigger_source == "GRPC_ANOMALY"
    assert execution.status == "AWAITING_RESUBMISSION"  # plagiarism -> self-correction branch
    assert {"CRITICAL_ANOMALY", "RESUBMISSION_REQUESTED"} <= {e["event"] for e in n8n_events}


@pytest.mark.django_db(transaction=True)
def test_trigger_urgent_audit_unary(demo, stub):
    res = stub.TriggerUrgentAudit(pb2.AuditRequest(node_code="PRJ-TUN-002", reason="Audit urgent demandé"))
    status, thread_id = res.status.split(":")
    assert status == "AWAITING_RESUBMISSION"  # leaky project: secrets + SQL injection
    with pytest.raises(grpc.RpcError) as err:
        stub.TriggerUrgentAudit(pb2.AuditRequest(node_code="PRJ-NOPE-000", reason="x"))
    assert err.value.code() == grpc.StatusCode.NOT_FOUND

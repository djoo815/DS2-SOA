"""
Django signal bus: every evaluation snapshot ingested (gRPC stream) is scored by the ML engine.
A CRITICAL anomaly (plagiarism / vulnerability) is pushed to n8n and starts an agent audit.
"""
from django.dispatch import Signal, receiver

from .ml_anomaly import default_engine
from .models import AgentLoopExecution, AnomalyAndForecastEvent
from .notifications import broadcast, notify_n8n

# sender = ingestion protocol ("gRPC"); kwargs: project, snapshot {TEST_PASS, COMPLEXITY, AST_SIMILARITY, SECURITY, timestamp}
evaluation_snapshot_ingested = Signal()

BUSY = [AgentLoopExecution.Status.RUNNING, AgentLoopExecution.Status.AWAITING_RESUBMISSION,
        AgentLoopExecution.Status.AWAITING_MENTOR]


@receiver(evaluation_snapshot_ingested)
def run_anomaly_detection(sender, project, snapshot, **kwargs):
    """Returns {"anomaly": bool, "thread_id": agent thread started or ""}."""
    history = list(project.readings.filter(metric_type="TEST_PASS").order_by("timestamp").values_list("value", flat=True))
    report = default_engine.analyze(snapshot, history)
    broadcast("telemetry", {"project_code": project.project_code, "timestamp": snapshot["timestamp"],
                            **{k: snapshot[k] for k in ("TEST_PASS", "COMPLEXITY", "AST_SIMILARITY", "SECURITY")}})
    if not report["is_anomaly"]:
        return {"anomaly": False, "thread_id": ""}

    AnomalyAndForecastEvent.objects.create(
        project=project, anomaly_type=report["anomaly_type"], severity=report["severity"],
        isolation_forest_score=report["isolation_forest_score"], z_score=report["z_score"],
        forecasted_test_pass_next=report["forecasted_test_pass_next"],
    )
    payload = {"project_code": project.project_code, "student": project.owner.username,
               "university": project.university.name, "severity": report["severity"],
               "anomaly_type": report["anomaly_type"]}
    broadcast("anomaly", payload)
    if report["severity"] != "CRITICAL":
        return {"anomaly": True, "thread_id": ""}

    notify_n8n("CRITICAL_ANOMALY", payload)
    if project.agent_executions.filter(status__in=BUSY).exists():
        return {"anomaly": True, "thread_id": ""}  # an audit is already in progress for this project
    from agent.langgraph_agent import start_agent_loop

    execution = start_agent_loop(
        project.project_code,
        f"Alerte gRPC automatique : {report['anomaly_type']} détecté sur {project.project_code}",
        AgentLoopExecution.Trigger.GRPC_ANOMALY,
    )
    return {"anomaly": True, "thread_id": execution.thread_id}

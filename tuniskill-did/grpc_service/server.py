"""
gRPC Telemetry Ingestion & Urgent Audit Server (proto3 + grpcio), TuniSkill-DID.
Implements TelemetryIngestService (protos/tunisovereign.proto):

  StreamTelemetry     client-streaming: the evaluation sandboxes push signed metric packets
                      (node_code = project code). Each packet's HMAC-SHA256 is verified, readings are stored,
                      and every complete 4-metric snapshot fires the `evaluation_snapshot_ingested` signal
                      (ML anomaly detection -> CRITICAL -> agent audit).
  TriggerUrgentAudit  unary: starts an agent audit for one project.

    python grpc_service/server.py      # listens on GRPC_PORT (default 50051)
"""
import hmac
import os
import sys
from concurrent import futures
from datetime import datetime

import django
import grpc

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings  # noqa: E402
from django.db import close_old_connections  # noqa: E402

from backend.tunisovereign_core.models import AgentLoopExecution, EvaluationReading, StudentProject  # noqa: E402
from backend.tunisovereign_core.signals import BUSY, evaluation_snapshot_ingested  # noqa: E402
from grpc_service import tunisovereign_pb2 as pb2  # noqa: E402
from grpc_service import tunisovereign_pb2_grpc as pb2_grpc  # noqa: E402
from simulator.tunisian_simulator import sign_packet  # noqa: E402

METRICS = set(EvaluationReading.MetricType.values)


class TelemetryIngestServicer(pb2_grpc.TelemetryIngestServiceServicer):
    def StreamTelemetry(self, request_iterator, context):
        close_old_connections()
        accepted, anomaly, thread_id = 0, False, ""
        projects, snapshots = {}, {}
        for p in request_iterator:
            expected = sign_packet(p.node_code, p.governorate, p.metric_type, p.value, p.iso_timestamp,
                                   settings.GRPC_HMAC_SECRET)
            if p.metric_type not in METRICS or not hmac.compare_digest(expected, p.signature_hmac):
                continue  # forged / unknown packet: dropped
            if p.node_code not in projects:
                projects[p.node_code] = StudentProject.objects.select_related("owner", "university") \
                    .filter(project_code=p.node_code).first()
            project = projects[p.node_code]
            if project is None:
                continue
            EvaluationReading.objects.create(project=project, timestamp=datetime.fromisoformat(p.iso_timestamp),
                                             metric_type=p.metric_type, value=p.value)
            accepted += 1
            snap = snapshots.setdefault((p.node_code, p.iso_timestamp), {"timestamp": p.iso_timestamp})
            snap[p.metric_type] = p.value
            if METRICS <= snap.keys():  # the 4 metrics of this push have arrived
                del snapshots[(p.node_code, p.iso_timestamp)]
                for _, result in evaluation_snapshot_ingested.send(sender="gRPC", project=project, snapshot=snap):
                    anomaly = anomaly or result["anomaly"]
                    thread_id = result["thread_id"] or thread_id
        close_old_connections()
        return pb2.IngestAck(accepted_count=accepted, anomaly_triggered=anomaly, agent_thread_id=thread_id)

    def TriggerUrgentAudit(self, request, context):
        from agent.langgraph_agent import start_agent_loop

        close_old_connections()
        project = StudentProject.objects.filter(project_code=request.node_code).first()
        if project is None:
            context.abort(grpc.StatusCode.NOT_FOUND, f"Unknown project {request.node_code}")
        running = project.agent_executions.filter(status__in=BUSY).first()
        execution = running or start_agent_loop(project.project_code, request.reason,
                                                AgentLoopExecution.Trigger.GRPC_ANOMALY)
        receipt = getattr(execution, "zk_receipt", None)
        return pb2.AuditResponse(status=f"{execution.status}:{execution.thread_id}",
                                 tx_hash=receipt.tx_hash if receipt else "")


def build_server(port: int):
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    pb2_grpc.add_TelemetryIngestServiceServicer_to_server(TelemetryIngestServicer(), server)
    bound = server.add_insecure_port(f"[::]:{port}")
    return server, bound


if __name__ == "__main__":
    srv, port = build_server(int(os.getenv("GRPC_PORT", "50051")))
    srv.start()
    print(f"[TuniSkill-DID gRPC Server] Listening on port {port} (proto3 binary transport)...", flush=True)
    srv.wait_for_termination()

"""
TuniSkill-DID Code-Evaluation Sandbox Simulator.

Plays the role of the isolated sandboxes that evaluate student repositories and streams
their metrics to Django over gRPC (client-streaming StreamTelemetry).

Realism:
- diurnal pattern: students mostly push in the evening (18h-01h); late-night pushes have lower test pass rates
- seasonal pattern: pushes become more frequent as the project deadline approaches
- learning curve: test pass rate grows from ~40% to ~90% over successive submissions
- reproducible: fixed seed
- controlled anomaly injection (labelled, used for Precision/Recall/F1):
    PLAGIARISM       AST similarity jumps to 85-98%
    SECRET_LEAK      1-3 high-severity security findings (hard-coded secret / f-string SQL)
    SUSPICIOUS_JUMP  test pass rate jumps from <40% to 100% in one push

Usage:
    python simulator/tunisian_simulator.py --dry-run
    python simulator/tunisian_simulator.py --target localhost:50051 --inject PRJ-TUN-002:PLAGIARISM:8
"""
import argparse
import hashlib
import hmac
import math
import os
import random
import sys
from datetime import datetime, timedelta, timezone

# Codes shared with the `seed_demo` management command.
DEMO_PROJECTS = [
    {"project_code": "PRJ-TUN-001", "governorate": "Tunis"},
    {"project_code": "PRJ-TUN-002", "governorate": "Tunis"},
    {"project_code": "PRJ-SFX-001", "governorate": "Sfax"},
    {"project_code": "PRJ-SOU-001", "governorate": "Sousse"},
    {"project_code": "PRJ-MON-001", "governorate": "Monastir"},
    {"project_code": "PRJ-GAF-001", "governorate": "Gafsa"},
]
ANOMALY_TYPES = ("PLAGIARISM", "SECRET_LEAK", "SUSPICIOUS_JUMP")
DEADLINE = datetime(2026, 12, 8, 23, 59, tzinfo=timezone.utc)
# Probability weight of a push per hour of day (evening peak).
HOUR_WEIGHTS = [3, 2, 1, 1, 1, 1, 1, 1, 2, 3, 4, 4, 3, 3, 4, 4, 5, 6, 8, 9, 10, 10, 9, 6]


def generate_evaluation_snapshots(projects=None, n_snapshots=12, seed=42, inject=None):
    """
    Returns a list of labelled snapshots, one per (project, push):
    {project_code, governorate, timestamp, TEST_PASS, COMPLEXITY, AST_SIMILARITY, SECURITY, label, anomaly_type}
    `inject` maps project_code -> (anomaly_type, snapshot_index).
    """
    rng = random.Random(seed)
    projects = projects or DEMO_PROJECTS
    inject = inject or {}
    snapshots = []
    for project in projects:
        # Seasonal: gaps between pushes shrink as the deadline gets closer (backwards from deadline).
        offsets_days, gap = [], 0.4
        for _ in range(n_snapshots):
            offsets_days.append(gap)
            gap += 0.4 + 0.25 * len(offsets_days)
        push_times = sorted(
            (DEADLINE - timedelta(days=d)).replace(
                hour=rng.choices(range(24), weights=HOUR_WEIGHTS)[0], minute=rng.randint(0, 59)
            )
            for d in offsets_days
        )

        for i, day in enumerate(push_times):
            hour = day.hour
            progress = i / max(1, n_snapshots - 1)
            late_night_penalty = 6.0 if hour < 5 else 0.0
            test_pass = 40 + 50 * (1 - math.exp(-3 * progress)) - late_night_penalty + rng.gauss(0, 3)
            snap = {
                "project_code": project["project_code"],
                "governorate": project["governorate"],
                "timestamp": day,
                "TEST_PASS": min(100.0, max(0.0, test_pass)),
                "COMPLEXITY": max(1.0, rng.gauss(5.0, 1.0)),
                "AST_SIMILARITY": min(60.0, max(0.0, rng.gauss(18.0, 6.0))),
                "SECURITY": 0.0,
                "label": 0,
                "anomaly_type": "",
            }
            injected = inject.get(project["project_code"])
            if injected and injected[1] == i:
                kind = injected[0]
                snap["label"], snap["anomaly_type"] = 1, kind
                if kind == "PLAGIARISM":
                    snap["AST_SIMILARITY"] = rng.uniform(85.0, 98.0)
                elif kind == "SECRET_LEAK":
                    snap["SECURITY"] = float(rng.randint(1, 3))
                elif kind == "SUSPICIOUS_JUMP":
                    snapshots[-1]["TEST_PASS"] = min(snapshots[-1]["TEST_PASS"], rng.uniform(20.0, 35.0))
                    snap["TEST_PASS"] = 100.0
            snapshots.append(snap)
    return snapshots


def sign_packet(node_code, governorate, metric_type, value, iso_ts, secret):
    payload = f"{node_code}|{governorate}|{metric_type}|{value:.4f}|{iso_ts}"
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def snapshot_to_packets(snapshot, secret):
    """One snapshot -> 4 signed TelemetryPacket dicts sharing the same timestamp."""
    iso_ts = snapshot["timestamp"].isoformat()
    packets = []
    for metric in ("TEST_PASS", "COMPLEXITY", "AST_SIMILARITY", "SECURITY"):
        value = round(float(snapshot[metric]), 4)
        packets.append({
            "node_code": snapshot["project_code"],
            "governorate": snapshot["governorate"],
            "metric_type": metric,
            "value": value,
            "iso_timestamp": iso_ts,
            "signature_hmac": sign_packet(
                snapshot["project_code"], snapshot["governorate"], metric, value, iso_ts, secret
            ),
        })
    return packets


def stream_to_grpc(target, snapshots, secret):
    import grpc

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from grpc_service import tunisovereign_pb2, tunisovereign_pb2_grpc

    def packet_iter():
        for snap in snapshots:
            for p in snapshot_to_packets(snap, secret):
                yield tunisovereign_pb2.TelemetryPacket(**p)

    with grpc.insecure_channel(target) as channel:
        grpc.channel_ready_future(channel).result(timeout=30)
        stub = tunisovereign_pb2_grpc.TelemetryIngestServiceStub(channel)
        return stub.StreamTelemetry(packet_iter(), timeout=600)


def _parse_inject(values):
    inject = {}
    for item in values or []:
        code, kind, index = item.split(":")
        if kind not in ANOMALY_TYPES:
            raise SystemExit(f"Unknown anomaly type {kind}; choose from {ANOMALY_TYPES}")
        inject[code] = (kind, int(index))
    return inject


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--target", default=os.getenv("GRPC_TARGET", "localhost:50051"))
    parser.add_argument("--snapshots", type=int, default=12)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--inject", action="append", help="PROJECT_CODE:TYPE:INDEX (repeatable)")
    parser.add_argument("--dry-run", action="store_true", help="print instead of streaming")
    args = parser.parse_args()

    snaps = generate_evaluation_snapshots(n_snapshots=args.snapshots, seed=args.seed, inject=_parse_inject(args.inject))
    secret = os.getenv("GRPC_HMAC_SECRET", "tunisovereign-hmac")
    if args.dry_run:
        for s in snaps:
            flag = f"  <-- {s['anomaly_type']}" if s["label"] else ""
            print(f"{s['timestamp']:%Y-%m-%d %H:%M} {s['project_code']} test={s['TEST_PASS']:5.1f}% "
                  f"cx={s['COMPLEXITY']:.1f} sim={s['AST_SIMILARITY']:5.1f}% sec={s['SECURITY']:.0f}{flag}")
    else:
        ack = stream_to_grpc(args.target, snaps, secret)
        print(f"IngestAck: accepted={ack.accepted_count} anomaly_triggered={ack.anomaly_triggered} "
              f"agent_thread_id={ack.agent_thread_id!r}")

"""
Dual ML anomaly detector for code-evaluation snapshots (Track 6):
  1. IsolationForest on [TEST_PASS, COMPLEXITY, AST_SIMILARITY, SECURITY]
  2. Rolling z-score on the project's TEST_PASS history (catches "20% -> 100% in one push")
  + rolling-trend forecast of the next TEST_PASS value
  + reproducible Precision / Recall / F1 harness on labelled synthetic anomalies (simulator).

Severity rules follow the spec's Track 6 thresholds (Table 2):
  CRITICAL  plagiarised AST signature (similarity >= 80%) or any high-severity security finding
  MEDIUM    IsolationForest outlier or z >= 3 on the latest test-pass increment (sudden rise)
  LOW       normal envelope
"""
import os
import sys

import numpy as np
from sklearn.ensemble import IsolationForest
from sklearn.metrics import f1_score, precision_score, recall_score

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from simulator.tunisian_simulator import DEMO_PROJECTS, generate_evaluation_snapshots

FEATURES = ["TEST_PASS", "COMPLEXITY", "AST_SIMILARITY", "SECURITY"]
PLAGIARISM_SIMILARITY = 80.0
Z_THRESHOLD = 3.0


def rolling_zscore(history, window=5):
    """
    z-score of the latest test-pass *increment* against the previous `window` increments.
    Using increments (not raw values) ignores the normal learning curve; only sudden rises matter.
    """
    diffs = np.diff(np.asarray(history, dtype=float))
    if len(diffs) < 3:
        return 0.0
    previous = diffs[-window - 1:-1]
    std = max(previous.std(), 5.0)  # floor = typical push-to-push noise (~5 points)
    return float((diffs[-1] - previous.mean()) / std)


def forecast_next(history, window=5):
    """Rolling linear trend over the last `window` values, clipped to [0, 100]."""
    if not history:
        return 0.0
    recent = np.asarray(history[-window:], dtype=float)
    if len(recent) < 2:
        return float(recent[-1])
    slope, intercept = np.polyfit(np.arange(len(recent)), recent, 1)
    return float(np.clip(intercept + slope * len(recent), 0.0, 100.0))


def classify(snapshot, z, if_outlier):
    if snapshot["AST_SIMILARITY"] >= PLAGIARISM_SIMILARITY:
        return "CRITICAL", "PLAGIARISM"
    if snapshot["SECURITY"] >= 1:
        return "CRITICAL", "SECURITY_VULNERABILITY"
    if z >= Z_THRESHOLD:
        return "MEDIUM", "SUSPICIOUS_JUMP"
    if if_outlier:
        return "MEDIUM", "STATISTICAL_OUTLIER"
    return "LOW", ""


class TunisianTelemetryAnomalyEngine:
    def __init__(self, contamination: float = 0.01, random_state: int = 42):
        self.model = IsolationForest(n_estimators=150, contamination=contamination, random_state=random_state)
        self.fitted = False

    def fit_on_normal_simulation(self, n_snapshots: int = 30, seed: int = 7):
        normal = generate_evaluation_snapshots(n_snapshots=n_snapshots, seed=seed)
        self.model.fit(np.array([[s[f] for f in FEATURES] for s in normal]))
        self.fitted = True
        return self

    def analyze(self, snapshot: dict, test_pass_history: list) -> dict:
        """`snapshot` holds the 4 FEATURES; `test_pass_history` ends with the snapshot's TEST_PASS."""
        if not self.fitted:
            self.fit_on_normal_simulation()
        x = np.array([[snapshot[f] for f in FEATURES]])
        if_score = float(-self.model.score_samples(x)[0])  # higher = more anomalous
        if_outlier = bool(self.model.predict(x)[0] == -1)
        z = rolling_zscore(test_pass_history)
        severity, anomaly_type = classify(snapshot, z, if_outlier)
        return {
            "is_anomaly": severity != "LOW",
            "severity": severity,
            "anomaly_type": anomaly_type,
            "isolation_forest_score": round(if_score, 4),
            "isolation_forest_outlier": if_outlier,
            "z_score": round(z, 3),
            "forecasted_test_pass_next": round(forecast_next(test_pass_history), 2),
        }

    def evaluate_benchmark(self, n_snapshots: int = 40, seed: int = 2026) -> dict:
        """Precision / Recall / F1 of (a) IsolationForest alone and (b) the hybrid detector used in production."""
        # 4 simulated cohorts per demo project, each with one injected anomaly at a random push index.
        rng = np.random.default_rng(seed)
        kinds = ["PLAGIARISM", "SECRET_LEAK", "SUSPICIOUS_JUMP"]
        cohorts = []
        for k, project in enumerate(DEMO_PROJECTS * 4):
            item = (kinds[k % 3], int(rng.integers(3, n_snapshots)))
            cohorts.append(
                generate_evaluation_snapshots([project], n_snapshots, seed + k, {project["project_code"]: item})
            )

        self.fit_on_normal_simulation()
        flat = [s for cohort in cohorts for s in cohort]
        outliers = self.model.predict(np.array([[s[f] for f in FEATURES] for s in flat])) == -1  # batch
        y_true = [s["label"] for s in flat]
        y_if = [int(o) for o in outliers]
        y_hybrid, i = [], 0
        for cohort in cohorts:
            history = []
            for s in cohort:
                history.append(s["TEST_PASS"])
                severity, _ = classify(s, rolling_zscore(history), bool(outliers[i]))
                y_hybrid.append(int(severity != "LOW"))
                i += 1

        def metrics(y_pred):
            return {
                "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
                "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
                "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
                "detected": int(sum(y_pred)),
            }

        return {
            "samples": len(y_true),
            "injected_anomalies": int(sum(y_true)),
            "isolation_forest_only": metrics(y_if),
            "hybrid_detector": metrics(y_hybrid),
        }


default_engine = TunisianTelemetryAnomalyEngine()  # shared by the Django signal receiver and the agent

if __name__ == "__main__":
    print("ML Anomaly Evaluation Metrics:", TunisianTelemetryAnomalyEngine().evaluate_benchmark())

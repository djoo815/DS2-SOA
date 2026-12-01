"""
TuniSkill-DID domain models (Track 6), adapted from the 7 starter-template models:
  CooperativeUnit   -> University
  ResourceNodePlot  -> StudentProject
  TelemetryReading  -> EvaluationReading   (metrics streamed by the code-evaluation sandbox)
  + MarketCompetency (job-market demand, refreshed daily by n8n)
"""
import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q


class StakeholderUser(AbstractUser):
    class Role(models.TextChoices):
        STUDENT = "STUDENT", "Student / Graduate"
        MENTOR_AUDITOR = "MENTOR_AUDITOR", "University Mentor / Auditor"
        NATIONAL_ADMIN = "NATIONAL_ADMIN", "University / Ministry Admin"
        AGENT_SERVICE = "AGENT_SERVICE", "Autonomous AI Agent & MCP Service Account"

    role = models.CharField(max_length=24, choices=Role.choices, default=Role.STUDENT)
    governorate = models.CharField(max_length=64, db_index=True, default="Tunis")
    wallet_address = models.CharField(max_length=42, blank=True, null=True)
    preferred_dialect = models.CharField(max_length=16, default="ar-TN")
    university = models.ForeignKey(
        "University", on_delete=models.SET_NULL, null=True, blank=True, related_name="members"
    )


class University(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120, unique=True)
    governorate = models.CharField(max_length=64, db_index=True)
    min_competency_threshold = models.FloatField(
        default=85.0, help_text="Minimum test pass rate (%) required to mint a credential"
    )
    contract_address = models.CharField(max_length=42, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "universities"
        constraints = [
            models.CheckConstraint(
                condition=Q(min_competency_threshold__gte=0) & Q(min_competency_threshold__lte=100),
                name="university_threshold_0_100",
            )
        ]

    def __str__(self):
        return self.name


class StudentProject(models.Model):
    university = models.ForeignKey(University, on_delete=models.CASCADE, related_name="projects")
    owner = models.ForeignKey(StakeholderUser, on_delete=models.CASCADE, related_name="projects")
    project_code = models.CharField(max_length=32, unique=True)
    title = models.CharField(max_length=160)
    tech_stack = models.CharField(max_length=120, blank=True)
    repo_url = models.URLField(blank=True)
    source_archive = models.FileField(upload_to="submissions/", blank=True, help_text=".zip of the Python sources")
    is_credential_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.project_code


class EvaluationReading(models.Model):
    class MetricType(models.TextChoices):
        TEST_PASS = "TEST_PASS", "Test pass rate (%)"
        COMPLEXITY = "COMPLEXITY", "Average cyclomatic complexity"
        AST_SIMILARITY = "AST_SIMILARITY", "Max AST similarity with other submissions (%)"
        SECURITY = "SECURITY", "High-severity security findings (count)"

    class Protocol(models.TextChoices):
        GRPC = "gRPC", "gRPC"
        REST = "REST", "REST"

    project = models.ForeignKey(StudentProject, on_delete=models.CASCADE, related_name="readings")
    timestamp = models.DateTimeField(db_index=True)
    metric_type = models.CharField(max_length=16, choices=MetricType.choices)
    value = models.FloatField()
    ingestion_protocol = models.CharField(max_length=8, choices=Protocol.choices, default=Protocol.GRPC)

    class Meta:
        indexes = [models.Index(fields=["project", "metric_type", "-timestamp"])]


class AnomalyAndForecastEvent(models.Model):
    class AnomalyType(models.TextChoices):
        PLAGIARISM = "PLAGIARISM", "Plagiarized AST signature"
        SECURITY_VULNERABILITY = "SECURITY_VULNERABILITY", "Hard-coded secret / vulnerable SQL"
        SUSPICIOUS_JUMP = "SUSPICIOUS_JUMP", "Suspicious test-pass jump"
        STATISTICAL_OUTLIER = "STATISTICAL_OUTLIER", "IsolationForest outlier"

    class Severity(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        CRITICAL = "CRITICAL", "Critical (plagiarism / vulnerability)"

    project = models.ForeignKey(StudentProject, on_delete=models.CASCADE, related_name="anomalies")
    detected_at = models.DateTimeField(auto_now_add=True)
    anomaly_type = models.CharField(max_length=32, choices=AnomalyType.choices)
    severity = models.CharField(max_length=16, choices=Severity.choices)
    isolation_forest_score = models.FloatField()
    z_score = models.FloatField(default=0.0)
    forecasted_test_pass_next = models.FloatField(default=0.0)

    class Meta:
        indexes = [models.Index(fields=["project", "-detected_at"])]


class MarketCompetency(models.Model):
    class Region(models.TextChoices):
        EU = "EU", "European remote-first market"
        TN = "TN", "Tunisian tech hubs"

    skill = models.CharField(max_length=64)
    region = models.CharField(max_length=2, choices=Region.choices)
    demand_score = models.FloatField(help_text="0..1 share of job offers asking for the skill")
    source = models.CharField(max_length=120, default="seed")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["skill", "region"], name="unique_skill_per_region"),
            models.CheckConstraint(
                condition=Q(demand_score__gte=0) & Q(demand_score__lte=1), name="demand_score_0_1"
            ),
        ]


class AgentLoopExecution(models.Model):
    class Trigger(models.TextChoices):
        DARJA_TEXT = "DARJA_TEXT", "Darja text"
        DARJA_VOICE = "DARJA_VOICE", "Darja voice note"
        GRPC_ANOMALY = "GRPC_ANOMALY", "gRPC anomaly"

    class Status(models.TextChoices):
        RUNNING = "RUNNING", "Running"
        AWAITING_RESUBMISSION = "AWAITING_RESUBMISSION", "Awaiting student resubmission"
        AWAITING_MENTOR = "AWAITING_MENTOR", "Awaiting mentor approval"
        CREDENTIAL_MINTED = "CREDENTIAL_MINTED", "Credential minted"
        REJECTED = "REJECTED", "Rejected"

    project = models.ForeignKey(
        StudentProject, on_delete=models.CASCADE, null=True, related_name="agent_executions"
    )
    thread_id = models.CharField(max_length=64, unique=True)
    trigger_source = models.CharField(max_length=16, choices=Trigger.choices)
    darja_transcript = models.TextField(blank=True)
    parsed_intent_json = models.JSONField(default=dict)
    mcp_tools_invoked = models.JSONField(default=list)
    skills_executed = models.JSONField(default=list)
    node_trace = models.JSONField(default=list)
    socratic_questions = models.JSONField(default=list)
    final_recommendation = models.TextField(blank=True)
    confidence_score = models.FloatField(default=0.0)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.RUNNING)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class OnChainZKReceipt(models.Model):
    agent_execution = models.OneToOneField(
        AgentLoopExecution, on_delete=models.CASCADE, related_name="zk_receipt"
    )
    zk_commitment_hash = models.CharField(max_length=66, unique=True)
    public_inputs_json = models.JSONField(default=dict)
    tx_hash = models.CharField(max_length=66, unique=True)
    block_number = models.PositiveIntegerField()
    network_name = models.CharField(max_length=48, default="Foundry-Anvil-Local")
    is_verified_on_chain = models.BooleanField(default=True)
    verifiable_credential = models.JSONField(default=dict, help_text="W3C VC handed to the student")
    issuer_did = models.CharField(max_length=128)
    subject_did = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)

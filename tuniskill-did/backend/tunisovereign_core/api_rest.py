"""
Django 6 REST API Layer (Django REST Framework + SimpleJWT), TuniSkill-DID (Track 6)

Auth
  POST /api/auth/register/        public sign-up creates a STUDENT; a NATIONAL_ADMIN may create any role
  POST /api/auth/login/           JWT pair with custom claims: role, governorate, wallet_address, university
  POST /api/auth/refresh/
Resources (JWT, scoped by role: student = own projects, mentor = own university, admin/agent = all)
  /api/v1/universities/  /api/v1/projects/  /api/v1/telemetry/  /api/v1/anomalies/
  /api/v1/agent-executions/<thread_id>/  (+ POST .../resume/)   /api/v1/zk-receipts/
Agent & boundary
  POST /api/v1/darja-intent/          Darja text or voice note -> starts the LangGraph agent
  POST /api/v1/external-jobmarket/    n8n daily job-market sync (X-Service-Token)
  POST /api/v1/credentials/verify/    public: an employer verifies a W3C VC against the blockchain
"""
import zipfile

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import generics, mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action, api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import (
    AgentLoopExecution,
    AnomalyAndForecastEvent,
    EvaluationReading,
    MarketCompetency,
    OnChainZKReceipt,
    StakeholderUser,
    StudentProject,
    University,
)

Role = StakeholderUser.Role
Status = AgentLoopExecution.Status


# ============================================================================
# 1. Authentication: custom JWT claims (n8n service token: see authentication.py)
# ============================================================================
class SovereignTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user: StakeholderUser):
        token = super().get_token(user)
        token["role"] = user.role
        token["governorate"] = user.governorate
        token["wallet_address"] = user.wallet_address or ""
        token["preferred_dialect"] = user.preferred_dialect
        token["university"] = user.university.name if user.university else ""
        return token


class SovereignTokenObtainPairView(TokenObtainPairView):
    serializer_class = SovereignTokenObtainPairSerializer


# ============================================================================
# 2. Role-Based Permission Classes + per-role queryset scoping
# ============================================================================
def has_role(user, *roles):
    return bool(user and user.is_authenticated and user.role in roles)


class IsStudent(permissions.BasePermission):
    def has_permission(self, request, view):
        return has_role(request.user, Role.STUDENT)


class IsMentorAuditor(permissions.BasePermission):
    def has_permission(self, request, view):
        return has_role(request.user, Role.MENTOR_AUDITOR, Role.NATIONAL_ADMIN, Role.AGENT_SERVICE)


class IsNationalAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return has_role(request.user, Role.NATIONAL_ADMIN)


class ReadOnlyOrNationalAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        return has_role(request.user, Role.NATIONAL_ADMIN)


class QueryParamFilterMixin:
    """`?field=value` filtering restricted to the whitelisted `filter_fields` (e.g. ?severity=CRITICAL)."""

    filter_fields = []

    def filter_queryset(self, queryset):
        params = {f: self.request.query_params[f] for f in self.filter_fields if f in self.request.query_params}
        try:
            return super().filter_queryset(queryset).filter(**params)
        except DjangoValidationError as exc:  # e.g. a malformed UUID
            raise serializers.ValidationError(exc.messages)


def scope(user, queryset, prefix=""):
    """`prefix` is the lookup path from the queryset's model to StudentProject ('' for projects)."""
    if user.role == Role.STUDENT:
        return queryset.filter(**{f"{prefix}owner": user})
    if user.role == Role.MENTOR_AUDITOR:
        return queryset.filter(**{f"{prefix}university": user.university})
    return queryset


# ============================================================================
# 3. Serializers
# ============================================================================
class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, validators=[validate_password])

    class Meta:
        model = StakeholderUser
        fields = ["id", "username", "password", "email", "first_name", "last_name", "role",
                  "governorate", "wallet_address", "preferred_dialect", "university"]
        extra_kwargs = {"role": {"required": False}}

    def validate_wallet_address(self, value):
        if value and not (value.startswith("0x") and len(value) == 42):
            raise serializers.ValidationError("Expected a 0x-prefixed 20-byte EVM address.")
        return value

    def create(self, validated_data):
        return StakeholderUser.objects.create_user(**validated_data)


class UniversitySerializer(serializers.ModelSerializer):
    class Meta:
        model = University
        fields = "__all__"


class StudentProjectSerializer(serializers.ModelSerializer):
    owner = serializers.SlugRelatedField(slug_field="username", read_only=True)

    class Meta:
        model = StudentProject
        fields = "__all__"
        read_only_fields = ["university", "is_credential_active"]

    def validate_source_archive(self, value):
        if not value.name.endswith(".zip") or not zipfile.is_zipfile(value):
            raise serializers.ValidationError("Upload a .zip archive of your Python sources.")
        value.seek(0)
        return value


class EvaluationReadingSerializer(serializers.ModelSerializer):
    class Meta:
        model = EvaluationReading
        fields = "__all__"


class AnomalyAndForecastEventSerializer(serializers.ModelSerializer):
    project_code = serializers.CharField(source="project.project_code", read_only=True)

    class Meta:
        model = AnomalyAndForecastEvent
        fields = "__all__"


class OnChainZKReceiptSerializer(serializers.ModelSerializer):
    class Meta:
        model = OnChainZKReceipt
        fields = "__all__"


class AgentLoopExecutionSerializer(serializers.ModelSerializer):
    project_code = serializers.CharField(source="project.project_code", read_only=True)
    zk_receipt = OnChainZKReceiptSerializer(read_only=True)

    class Meta:
        model = AgentLoopExecution
        fields = "__all__"


class DarjaIntentSerializer(serializers.Serializer):
    project_code = serializers.CharField()
    text = serializers.CharField(required=False, allow_blank=True)
    audio = serializers.FileField(required=False)
    student_username = serializers.CharField(required=False, help_text="only for the n8n service account")

    def validate(self, data):
        if not data.get("text") and not data.get("audio"):
            raise serializers.ValidationError("Send a Darja `text` or an `audio` voice note.")
        return data


class ResumeSerializer(serializers.Serializer):
    approved = serializers.BooleanField(required=False)
    comment = serializers.CharField(required=False, allow_blank=True, default="")
    resubmitted = serializers.BooleanField(required=False)


class MarketCompetencyItemSerializer(serializers.Serializer):
    skill = serializers.CharField(max_length=64)
    region = serializers.ChoiceField(choices=MarketCompetency.Region.choices)
    demand_score = serializers.FloatField(min_value=0, max_value=1)
    source = serializers.CharField(max_length=120, default="n8n")


# ============================================================================
# 4. Views
# ============================================================================
class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]

    def perform_create(self, serializer):
        if has_role(self.request.user, Role.NATIONAL_ADMIN):
            serializer.save()
        else:
            serializer.save(role=Role.STUDENT)  # nobody can self-register as mentor/admin


class UniversityViewSet(QueryParamFilterMixin, viewsets.ModelViewSet):
    queryset = University.objects.order_by("name")
    serializer_class = UniversitySerializer
    permission_classes = [ReadOnlyOrNationalAdmin]
    filter_fields = ["governorate"]


class StudentProjectViewSet(QueryParamFilterMixin, viewsets.ModelViewSet):
    serializer_class = StudentProjectSerializer
    filter_fields = ["university", "project_code"]

    def get_queryset(self):
        return scope(self.request.user, StudentProject.objects.select_related("owner").order_by("project_code"))

    def get_permissions(self):
        if self.action == "create":
            return [IsStudent()]
        if self.action == "destroy":
            return [IsNationalAdmin()]
        return [permissions.IsAuthenticated()]

    def perform_create(self, serializer):
        if not self.request.user.university:
            raise serializers.ValidationError({"university": "Your account is not linked to a university."})
        serializer.save(owner=self.request.user, university=self.request.user.university)

    def perform_update(self, serializer):
        if serializer.instance.owner != self.request.user:
            raise PermissionDenied("Only the project owner can resubmit it.")
        serializer.save()


class EvaluationReadingViewSet(QueryParamFilterMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = EvaluationReadingSerializer
    filter_fields = ["project__project_code", "metric_type"]

    def get_queryset(self):
        return scope(self.request.user, EvaluationReading.objects.order_by("timestamp"), "project__")

    def get_permissions(self):
        if self.action == "create":
            return [IsMentorAuditor()]
        return [permissions.IsAuthenticated()]

    def perform_create(self, serializer):
        serializer.save(ingestion_protocol=EvaluationReading.Protocol.REST)


class AnomalyAndForecastEventViewSet(QueryParamFilterMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = AnomalyAndForecastEventSerializer
    permission_classes = [IsMentorAuditor]
    filter_fields = ["severity", "anomaly_type", "project__project_code"]

    def get_queryset(self):
        return scope(self.request.user, AnomalyAndForecastEvent.objects.select_related("project")
                     .order_by("-detected_at"), "project__")


class AgentLoopExecutionViewSet(QueryParamFilterMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = AgentLoopExecutionSerializer
    lookup_field = "thread_id"
    filter_fields = ["status", "project__project_code"]

    def get_queryset(self):
        return scope(self.request.user, AgentLoopExecution.objects.select_related("project", "zk_receipt")
                     .order_by("-created_at"), "project__")

    @action(detail=True, methods=["post"])
    def resume(self, request, thread_id=None):
        """Mentor approval (AWAITING_MENTOR) or student resubmission (AWAITING_RESUBMISSION)."""
        from agent.langgraph_agent import resume_agent_loop

        execution = self.get_object()
        data = ResumeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = request.user
        if execution.status == Status.AWAITING_MENTOR:
            if not has_role(user, Role.MENTOR_AUDITOR, Role.NATIONAL_ADMIN):
                raise PermissionDenied("Only a mentor or an admin can approve a credential.")
            if "approved" not in request.data:  # DRF turns a missing form boolean into False: check presence
                raise serializers.ValidationError({"approved": "Required for a mentor decision."})
            payload = {"approved": data.validated_data["approved"], "comment": data.validated_data["comment"],
                       "mentor": user.username}
        elif execution.status == Status.AWAITING_RESUBMISSION:
            if execution.project.owner != user and not has_role(user, Role.NATIONAL_ADMIN):
                raise PermissionDenied("Only the project owner can resubmit.")
            if "resubmitted" not in request.data or not data.validated_data["resubmitted"]:
                raise serializers.ValidationError({"resubmitted": "Upload the fixed archive, then send true."})
            payload = {"resubmitted": True}
        else:
            return Response({"detail": f"Nothing to resume (status {execution.status})."}, status=status.HTTP_409_CONFLICT)
        execution = resume_agent_loop(execution.thread_id, payload)
        return Response(AgentLoopExecutionSerializer(execution).data)


class OnChainZKReceiptViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = OnChainZKReceiptSerializer

    def get_queryset(self):
        return scope(self.request.user, OnChainZKReceipt.objects.order_by("-block_number"), "agent_execution__project__")


def transcribe_darja(audio_file) -> str:
    """Groq Whisper (free tier) speech-to-text for a Darja voice note."""
    from groq import Groq

    result = Groq(api_key=settings.GROQ_API_KEY).audio.transcriptions.create(
        file=(audio_file.name, audio_file.read()), model=settings.GROQ_WHISPER_MODEL, language="ar"
    )
    return result.text


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def darja_intent_webhook(request):
    """
    POST /api/v1/darja-intent/  {project_code, text | audio, [student_username]}
    A STUDENT sends a message about their own project; n8n (service token) forwards Telegram/WhatsApp
    messages on behalf of `student_username`. Starts the LangGraph agent and returns its execution.
    """
    from agent.langgraph_agent import start_agent_loop

    data = DarjaIntentSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    v, user = data.validated_data, request.user
    if user.role == Role.STUDENT:
        student = user
    elif user.role == Role.AGENT_SERVICE and v.get("student_username"):
        student = StakeholderUser.objects.filter(username=v["student_username"], role=Role.STUDENT).first()
    else:
        raise PermissionDenied("Only students (or n8n with student_username) can send Darja intents.")
    project = StudentProject.objects.filter(project_code=v["project_code"], owner=student).first()
    if project is None:
        return Response({"detail": "Unknown project for this student."}, status=status.HTTP_404_NOT_FOUND)
    if project.agent_executions.filter(status__in=[Status.RUNNING, Status.AWAITING_RESUBMISSION,
                                                   Status.AWAITING_MENTOR]).exists():
        return Response({"detail": "An audit is already in progress for this project."}, status=status.HTTP_409_CONFLICT)

    trigger = AgentLoopExecution.Trigger.DARJA_TEXT
    text = v.get("text", "")
    if v.get("audio"):
        if not settings.GROQ_API_KEY:
            return Response({"detail": "Voice notes need GROQ_API_KEY (Whisper)."}, status=status.HTTP_400_BAD_REQUEST)
        text, trigger = transcribe_darja(v["audio"]), AgentLoopExecution.Trigger.DARJA_VOICE
    execution = start_agent_loop(project.project_code, text, trigger)
    return Response(AgentLoopExecutionSerializer(execution).data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsMentorAuditor])
def external_jobmarket(request):
    """POST /api/v1/external-jobmarket/  [{skill, region, demand_score, source}]  (daily n8n cron)."""
    if not has_role(request.user, Role.AGENT_SERVICE, Role.NATIONAL_ADMIN):
        raise PermissionDenied("Only the n8n service account or an admin can update market data.")
    items = MarketCompetencyItemSerializer(data=request.data, many=True)
    items.is_valid(raise_exception=True)
    for item in items.validated_data:
        MarketCompetency.objects.update_or_create(
            skill=item["skill"], region=item["region"],
            defaults={"demand_score": item["demand_score"], "source": item["source"]},
        )
    return Response({"updated": len(items.validated_data)})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
def verify_credential(request):
    """
    POST /api/v1/credentials/verify/  {"verifiable_credential": {...}}
    Public (employers have no account): recomputes the salted commitment from the VC and checks
    that this exact commitment, score and threshold are anchored on TuniSovereignLedger.sol.
    """
    from agent.langgraph_agent import _get_web3
    from agent.skills.tunisovereign_skills import W3CVerifiableCredentialMinterSkill
    from contracts.web3_zk_client import read_settlement

    vc = request.data.get("verifiable_credential")
    try:
        recomputed = W3CVerifiableCredentialMinterSkill().recompute_commitment(vc)
        claimed, subject = vc["proof"]["commitmentHash"], vc["credentialSubject"]
    except (KeyError, TypeError):
        return Response({"detail": "Malformed verifiable credential."}, status=status.HTTP_400_BAD_REQUEST)
    on_chain = read_settlement(_get_web3(), settings.CONTRACT_ADDRESS, recomputed)
    valid = (recomputed == claimed and on_chain["anchored"]
             and on_chain["achieved_score"] == subject["score"] and on_chain["min_threshold"] == subject["threshold"])
    return Response({"valid": valid, "commitment_matches": recomputed == claimed,
                     "recomputed_commitment": recomputed, "on_chain": on_chain})

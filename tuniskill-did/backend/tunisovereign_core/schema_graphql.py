"""
Strawberry GraphQL gateway (/graphql/) with DataLoader batching.

One round-trip fetches University -> Projects -> latest 10 Anomalies -> Agent executions -> ZK receipt.
Each level is loaded with ONE SQL query for all parents (DataLoader), so the query count stays constant
instead of growing with the number of universities/projects (no N+1).
"""
from collections import defaultdict
from typing import List, Optional

import strawberry
from asgiref.sync import sync_to_async
from strawberry.dataloader import DataLoader
from strawberry.django.views import AsyncGraphQLView
from strawberry.permission import BasePermission
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import AgentLoopExecution, AnomalyAndForecastEvent, OnChainZKReceipt, StudentProject, University


def _group(rows, key):
    grouped = defaultdict(list)
    for row in rows:
        grouped[getattr(row, key)].append(row)
    return grouped


@sync_to_async
def _projects_by_university(ids):
    grouped = _group(StudentProject.objects.filter(university_id__in=ids).select_related("owner")
                     .order_by("project_code"), "university_id")
    return [grouped[i] for i in ids]


@sync_to_async
def _anomalies_by_project(ids):
    grouped = _group(AnomalyAndForecastEvent.objects.filter(project_id__in=ids).order_by("-detected_at"), "project_id")
    return [grouped[i][:10] for i in ids]


@sync_to_async
def _executions_by_project(ids):
    grouped = _group(AgentLoopExecution.objects.filter(project_id__in=ids).order_by("-created_at"), "project_id")
    return [grouped[i] for i in ids]


@sync_to_async
def _receipt_by_execution(ids):
    found = {r.agent_execution_id: r for r in OnChainZKReceipt.objects.filter(agent_execution_id__in=ids)}
    return [found.get(i) for i in ids]


@strawberry.type
class ZKReceiptType:
    zk_commitment_hash: str
    tx_hash: str
    block_number: int
    network_name: str
    is_verified_on_chain: bool
    subject_did: str


@strawberry.type
class AgentExecutionType:
    id: strawberry.Private[int]
    thread_id: str
    trigger_source: str
    status: str
    final_recommendation: str
    confidence_score: float
    socratic_questions: List[str]

    @strawberry.field
    async def zk_receipt(self, info: strawberry.Info) -> Optional[ZKReceiptType]:
        r = await info.context["loaders"]["receipt"].load(self.id)
        return r and ZKReceiptType(zk_commitment_hash=r.zk_commitment_hash, tx_hash=r.tx_hash,
                                   block_number=r.block_number, network_name=r.network_name,
                                   is_verified_on_chain=r.is_verified_on_chain, subject_did=r.subject_did)


@strawberry.type
class AnomalyType:
    anomaly_type: str
    severity: str
    isolation_forest_score: float
    z_score: float
    forecasted_test_pass_next: float


@strawberry.type
class ProjectType:
    id: strawberry.Private[int]
    project_code: str
    title: str
    tech_stack: str
    owner_username: str
    is_credential_active: bool

    @strawberry.field
    async def anomalies(self, info: strawberry.Info) -> List[AnomalyType]:
        rows = await info.context["loaders"]["anomalies"].load(self.id)
        return [AnomalyType(anomaly_type=a.anomaly_type, severity=a.severity,
                            isolation_forest_score=a.isolation_forest_score, z_score=a.z_score,
                            forecasted_test_pass_next=a.forecasted_test_pass_next) for a in rows]

    @strawberry.field
    async def agent_executions(self, info: strawberry.Info) -> List[AgentExecutionType]:
        rows = await info.context["loaders"]["executions"].load(self.id)
        return [AgentExecutionType(id=e.id, thread_id=e.thread_id, trigger_source=e.trigger_source,
                                   status=e.status, final_recommendation=e.final_recommendation,
                                   confidence_score=e.confidence_score, socratic_questions=e.socratic_questions)
                for e in rows]


@strawberry.type
class UniversityType:
    id: strawberry.Private[str]
    name: str
    governorate: str
    min_competency_threshold: float

    @strawberry.field
    async def projects(self, info: strawberry.Info) -> List[ProjectType]:
        rows = await info.context["loaders"]["projects"].load(self.id)
        return [ProjectType(id=p.id, project_code=p.project_code, title=p.title, tech_stack=p.tech_stack,
                            owner_username=p.owner.username, is_credential_active=p.is_credential_active)
                for p in rows]


class IsAuthenticated(BasePermission):
    message = "Authentication required (Authorization: Bearer <JWT>)"

    def has_permission(self, source, info, **kwargs):
        user = info.context["user"]
        return bool(user and user.is_authenticated)


@sync_to_async
def _universities(governorate):
    qs = University.objects.order_by("name")
    if governorate:
        qs = qs.filter(governorate=governorate)
    return [UniversityType(id=u.id, name=u.name, governorate=u.governorate,
                           min_competency_threshold=u.min_competency_threshold) for u in qs]


@strawberry.type
class Query:
    @strawberry.field(permission_classes=[IsAuthenticated])
    async def universities(self, governorate: Optional[str] = None) -> List[UniversityType]:
        return await _universities(governorate)


schema = strawberry.Schema(query=Query)


def build_context(user):
    return {
        "user": user,
        "loaders": {
            "projects": DataLoader(load_fn=_projects_by_university),
            "anomalies": DataLoader(load_fn=_anomalies_by_project),
            "executions": DataLoader(load_fn=_executions_by_project),
            "receipt": DataLoader(load_fn=_receipt_by_execution),
        },
    }


class JWTGraphQLView(AsyncGraphQLView):
    async def get_context(self, request, response):
        auth = await sync_to_async(JWTAuthentication().authenticate)(request)
        return build_context(auth[0] if auth else None)

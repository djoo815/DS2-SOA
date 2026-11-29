from django.contrib import admin
from django.urls import include, path
from django.views.decorators.csrf import csrf_exempt
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from backend.tunisovereign_core import api_rest
from backend.tunisovereign_core.schema_graphql import JWTGraphQLView, schema

router = DefaultRouter()
router.register("universities", api_rest.UniversityViewSet, basename="university")
router.register("projects", api_rest.StudentProjectViewSet, basename="project")
router.register("telemetry", api_rest.EvaluationReadingViewSet, basename="telemetry")
router.register("anomalies", api_rest.AnomalyAndForecastEventViewSet, basename="anomaly")
router.register("agent-executions", api_rest.AgentLoopExecutionViewSet, basename="agent-execution")
router.register("zk-receipts", api_rest.OnChainZKReceiptViewSet, basename="zk-receipt")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/register/", api_rest.RegisterView.as_view(), name="register"),
    path("api/auth/login/", api_rest.SovereignTokenObtainPairView.as_view(), name="login"),
    path("api/auth/refresh/", TokenRefreshView.as_view(), name="refresh"),
    path("api/v1/darja-intent/", api_rest.darja_intent_webhook, name="darja-intent"),
    path("api/v1/external-jobmarket/", api_rest.external_jobmarket, name="external-jobmarket"),
    path("api/v1/credentials/verify/", api_rest.verify_credential, name="verify-credential"),
    path("api/v1/", include(router.urls)),
    path("graphql/", csrf_exempt(JWTGraphQLView.as_view(schema=schema)), name="graphql"),
]

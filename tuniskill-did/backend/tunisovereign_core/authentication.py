"""n8n calls Django with the shared `X-Service-Token` header and acts as the AGENT_SERVICE account."""
import hmac

from django.conf import settings
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import StakeholderUser


class ServiceTokenAuthentication(BaseAuthentication):
    def authenticate(self, request):
        token = request.headers.get("X-Service-Token")
        if not token:
            return None
        if not settings.N8N_SERVICE_TOKEN or not hmac.compare_digest(token, settings.N8N_SERVICE_TOKEN):
            raise AuthenticationFailed("Invalid service token")
        user, _ = StakeholderUser.objects.get_or_create(
            username="n8n-service", defaults={"role": StakeholderUser.Role.AGENT_SERVICE}
        )
        return user, None

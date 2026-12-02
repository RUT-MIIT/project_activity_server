from django.conf import settings

from ai.providers.cloudflare import CloudflareProvider
from ai.services import AIService


def build_ai_service() -> AIService:
    provider = CloudflareProvider(
        account_id=settings.CLOUDFLARE_ACCOUNT_ID,
        inference_token=settings.CLOUDFLARE_API_TOKEN,
        analytics_token=settings.CLOUDFLARE_ANALYTICS_TOKEN,
    )
    return AIService(image_provider=provider, usage_provider=provider)

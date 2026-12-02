import base64
import logging
from datetime import UTC, datetime
from io import BytesIO

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import APIException, ParseError
from rest_framework.parsers import JSONParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from ai.dependencies import build_ai_service
from ai.serializers import (
    DailyUsageSerializer,
    GeneratedImageSerializer,
    GenerateImageSerializer,
)
from ai.services import ProviderError, ProviderNotConfigured

logger = logging.getLogger(__name__)
MAX_JSON_BYTES = 1024 * 1024


class RequestTooLarge(APIException):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_detail = "Размер запроса превышает 1 МиБ."


class LimitedJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        body = stream.read(MAX_JSON_BYTES + 1)
        if len(body) > MAX_JSON_BYTES:
            raise RequestTooLarge
        return super().parse(BytesIO(body), media_type, parser_context)


class GenerateImageThrottle(UserRateThrottle):
    scope = "ai_generate"


class AIView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def provider_error(self, operation: str, message: str, error: ProviderError):
        if isinstance(error, ProviderNotConfigured):
            logger.warning("AI %s configuration is missing or invalid", operation)
            return Response(
                {"error": "AI-сервис временно недоступен"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        logger.warning("AI %s provider request failed", operation)
        return Response({"error": message}, status=status.HTTP_502_BAD_GATEWAY)


class GenerateImageView(AIView):
    parser_classes = [LimitedJSONParser]
    throttle_classes = [GenerateImageThrottle]

    @extend_schema(
        tags=["ai"],
        request=GenerateImageSerializer,
        responses={200: GeneratedImageSerializer},
    )
    def post(self, request):
        try:
            serializer = GenerateImageSerializer(data=request.data)
        except ParseError:
            return Response(
                {"error": "Некорректный JSON"}, status=status.HTTP_400_BAD_REQUEST
            )
        except RequestTooLarge as error:
            return Response({"error": error.detail}, status=error.status_code)
        if not serializer.is_valid():
            return Response(
                {"error": "Укажите непустой prompt до 2048 символов и steps: 2"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            jpeg = build_ai_service().generate_image(**serializer.validated_data)
        except ProviderError as error:
            return self.provider_error(
                "generation", "Не удалось сгенерировать изображение", error
            )
        encoded = base64.b64encode(jpeg).decode("ascii")
        return Response({"image": f"data:image/jpeg;base64,{encoded}"})


class UsageView(AIView):
    @extend_schema(tags=["ai"], responses={200: DailyUsageSerializer})
    def get(self, request):
        try:
            usage = build_ai_service().daily_usage(datetime.now(UTC).date())
        except ProviderError as error:
            return self.provider_error(
                "usage", "Ошибка получения статистики Cloudflare", error
            )
        return Response(DailyUsageSerializer(usage).data)

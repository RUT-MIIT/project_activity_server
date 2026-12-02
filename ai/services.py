from dataclasses import dataclass
from datetime import date
from typing import Protocol


class ProviderError(Exception):
    """The AI provider could not complete the operation."""


class ProviderNotConfigured(ProviderError):
    """Required settings for the operation are missing or invalid."""


@dataclass(frozen=True)
class ModelUsage:
    name: str
    requests: int
    neurons: float


@dataclass(frozen=True)
class DailyUsage:
    date: date
    used: float
    limit: int
    remaining: float
    percent: float
    requests: int
    average_per_request: float
    models: list[ModelUsage]


class ImageProvider(Protocol):
    def generate_jpeg(self, prompt: str, steps: int) -> bytes: ...


class UsageProvider(Protocol):
    daily_limit: int

    def read_usage(self, day: date) -> list[ModelUsage]: ...


@dataclass(frozen=True)
class AIService:
    image_provider: ImageProvider
    usage_provider: UsageProvider

    def generate_image(self, prompt: str, steps: int) -> bytes:
        return self.image_provider.generate_jpeg(prompt, steps)

    def daily_usage(self, day: date) -> DailyUsage:
        models = self.usage_provider.read_usage(day)
        used = sum(model.neurons for model in models)
        requests = sum(model.requests for model in models)
        limit = self.usage_provider.daily_limit
        return DailyUsage(
            date=day,
            used=used,
            limit=limit,
            remaining=max(0, limit - used),
            percent=min(100, used / limit * 100),
            requests=requests,
            average_per_request=used / requests if requests else 0,
            models=models,
        )

import base64
import json
import math
import re
from datetime import date, timedelta
from string import Template

import httpx

from ai.services import ModelUsage, ProviderError, ProviderNotConfigured

API_ROOT = "https://api.cloudflare.com/client/v4"
MODEL = "@cf/black-forest-labs/flux-1-schnell"
USAGE_QUERY = Template(
    """
    query {
        viewer {
            accounts(filter: { accountTag: $account }) {
                aiInferenceAdaptiveGroups(
                    limit: 1000
                    filter: { date_geq: $start, date_lt: $end }
                ) {
                    count
                    sum { totalNeurons }
                    dimensions { modelId date requestSource }
                }
            }
        }
    }
    """
)


class CloudflareProvider:
    daily_limit = 10_000

    def __init__(
        self, account_id: str, inference_token: str, analytics_token: str
    ) -> None:
        self.account_id = account_id
        self.inference_token = inference_token
        self.analytics_token = analytics_token

    def generate_jpeg(self, prompt: str, steps: int) -> bytes:
        data = self._post_json(
            f"/accounts/{self.account_id}/ai/run/{MODEL}",
            self.inference_token,
            {"prompt": prompt, "steps": steps},
            timeout=httpx.Timeout(25, connect=5),
        )
        result = data.get("result")
        image = result.get("image") if isinstance(result, dict) else None
        if data.get("success") is not True or not isinstance(image, str):
            raise ProviderError("Invalid image response")

        try:
            jpeg = base64.b64decode(image, validate=True)
        except ValueError:
            raise ProviderError("Invalid image encoding") from None
        if not jpeg.startswith(b"\xff\xd8\xff") or not jpeg.endswith(b"\xff\xd9"):
            raise ProviderError("Invalid JPEG markers")
        return jpeg

    def read_usage(self, day: date) -> list[ModelUsage]:
        query = USAGE_QUERY.substitute(
            account=json.dumps(self.account_id),
            start=json.dumps(day.isoformat()),
            end=json.dumps((day + timedelta(days=1)).isoformat()),
        )
        data = self._post_json(
            "/graphql", self.analytics_token, {"query": query}, timeout=10
        )
        if data.get("errors"):
            raise ProviderError("GraphQL errors")

        try:
            groups = data["data"]["viewer"]["accounts"][0]["aiInferenceAdaptiveGroups"]
            if not isinstance(groups, list):
                raise ValueError
            return [_read_usage_group(group) for group in groups]
        except (KeyError, IndexError, TypeError, ValueError, OverflowError):
            raise ProviderError("Invalid analytics response") from None

    def _post_json(
        self, path: str, token: str, payload: dict, *, timeout: float | httpx.Timeout
    ) -> dict:
        if not token or not re.fullmatch(r"[a-zA-Z0-9_-]+", self.account_id):
            raise ProviderNotConfigured("Cloudflare account or token is invalid")
        try:
            response = httpx.post(
                f"{API_ROOT}{path}",
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
                timeout=timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError):
            raise ProviderError("Cloudflare request failed") from None
        if not isinstance(body, dict):
            raise ProviderError("Invalid Cloudflare response")
        return body


def _read_usage_group(group: dict) -> ModelUsage:
    name = group["dimensions"]["modelId"]
    count = group["count"]
    total = group["sum"]["totalNeurons"]
    if not isinstance(name, str) or not name or type(count) is not int or count < 0:
        raise ValueError
    if isinstance(total, bool):
        raise ValueError
    neurons = float(total)
    if not math.isfinite(neurons) or neurons < 0:
        raise ValueError
    return ModelUsage(name, count, neurons)

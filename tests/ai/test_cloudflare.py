import base64
import json
from datetime import date

import httpx
import pytest

from ai.providers import cloudflare
from ai.providers.cloudflare import CloudflareProvider
from ai.services import AIService, ModelUsage, ProviderError, ProviderNotConfigured

JPEG = b"\xff\xd8\xff\xe0jpeg-fixture\xff\xd9"
DAY = date(2026, 12, 31)


@pytest.fixture
def provider():
    return CloudflareProvider("test-account", "inference-key", "analytics-key")


@pytest.fixture
def intercept_http(monkeypatch):
    def install(handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(cloudflare.httpx, "post", client.post)
        return client

    return install


def test_service_accepts_a_different_provider():
    class OtherProvider:
        daily_limit = 15

        def generate_jpeg(self, prompt, steps):
            assert (prompt, steps) == ("sample", 2)
            return JPEG

        def read_usage(self, day):
            assert day == DAY
            return [ModelUsage("other", 2, 2.5)]

    other_provider = OtherProvider()
    service = AIService(other_provider, other_provider)
    assert service.generate_image("sample", 2) == JPEG
    usage = service.daily_usage(DAY)
    assert (usage.limit, usage.used, usage.average_per_request) == (15, 2.5, 1.25)


def test_generate_sends_exact_payload_to_flux(provider, intercept_http):
    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == (
            "https://api.cloudflare.com/client/v4/accounts/test-account"
            "/ai/run/@cf/black-forest-labs/flux-1-schnell"
        )
        assert request.headers["authorization"] == "Bearer inference-key"
        assert json.loads(request.content) == {"prompt": "  Описание 🎨 ", "steps": 2}
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {"image": base64.b64encode(JPEG).decode()},
            },
        )

    with intercept_http(handler):
        assert provider.generate_jpeg("  Описание 🎨 ", 2) == JPEG


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"success": False}),
        httpx.Response(200, json={"success": True, "result": {"image": "!"}}),
        httpx.Response(200, json={"success": True, "result": {"image": "YWJj"}}),
        httpx.Response(200, text="invalid JSON"),
        httpx.Response(403, json={"errors": [{"message": "provider details"}]}),
        httpx.Response(302, headers={"Location": "https://example.com/"}),
    ],
)
def test_generate_rejects_bad_upstream_response(response, provider, intercept_http):
    with intercept_http(lambda request: response), pytest.raises(ProviderError):
        provider.generate_jpeg("sample", 2)


def test_timeout_is_translated(provider, intercept_http):
    def handler(request):
        raise httpx.ReadTimeout("upstream details", request=request)

    with intercept_http(handler), pytest.raises(ProviderError, match="request failed"):
        provider.generate_jpeg("sample", 2)


def analytics_response(groups):
    return {
        "data": {"viewer": {"accounts": [{"aiInferenceAdaptiveGroups": groups}]}},
    }


def test_analytics_preserves_groups_and_fractional_usage(provider, intercept_http):
    def handler(request):
        assert request.method == "POST"
        assert str(request.url) == "https://api.cloudflare.com/client/v4/graphql"
        assert request.headers["authorization"] == "Bearer analytics-key"
        query = json.loads(request.content)["query"]
        assert 'accountTag: "test-account"' in query
        assert 'date_geq: "2026-12-31", date_lt: "2027-01-01"' in query
        assert "dimensions { modelId date requestSource }" in query
        groups = [
            {
                "dimensions": {"modelId": "flux"},
                "count": 1,
                "sum": {"totalNeurons": 20.25},
            },
            {
                "dimensions": {"modelId": "flux"},
                "count": 2,
                "sum": {"totalNeurons": "10000.5"},
            },
        ]
        return httpx.Response(200, json=analytics_response(groups))

    with intercept_http(handler):
        usage = AIService(provider, provider).daily_usage(DAY)
    assert usage.date == DAY
    assert usage.models == [
        ModelUsage("flux", 1, 20.25),
        ModelUsage("flux", 2, 10000.5),
    ]
    assert usage.used == 10020.75
    assert usage.requests == 3
    assert (usage.limit, usage.remaining, usage.percent) == (10000, 0, 100)
    assert usage.average_per_request == 3340.25


def test_empty_analytics_is_valid(provider, intercept_http):
    with intercept_http(
        lambda request: httpx.Response(200, json=analytics_response([]))
    ):
        usage = AIService(provider, provider).daily_usage(DAY)
    assert usage.models == []
    assert (
        usage.used == usage.requests == usage.percent == usage.average_per_request == 0
    )
    assert usage.remaining == usage.limit == 10000


@pytest.mark.parametrize(
    "data",
    [
        {"errors": [{"message": "provider details"}], **analytics_response([])},
        {"data": {"viewer": {"accounts": []}}},
        analytics_response(None),
        analytics_response(
            [
                {
                    "dimensions": {"modelId": "flux"},
                    "count": 1,
                    "sum": {"totalNeurons": "NaN"},
                }
            ]
        ),
    ],
)
def test_analytics_rejects_errors_and_missing_data(data, provider, intercept_http):
    with (
        intercept_http(lambda request: httpx.Response(200, json=data)),
        pytest.raises(ProviderError),
    ):
        provider.read_usage(DAY)


def test_missing_credentials_do_not_send_requests(intercept_http):
    def handler(request):
        pytest.fail("Cloudflare should not be called")

    provider = CloudflareProvider("test-account", "", "")
    with intercept_http(handler):
        with pytest.raises(ProviderNotConfigured):
            provider.generate_jpeg("sample", 2)
        with pytest.raises(ProviderNotConfigured):
            provider.read_usage(DAY)

import base64
import json
from datetime import UTC, datetime
from unittest.mock import Mock

import httpx
import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from ai.providers import cloudflare
from ai.views import GenerateImageThrottle, MAX_JSON_BYTES

PAYLOAD = {"prompt": "  Описание проекта 🎨 ", "steps": 2}
JPEG = b"\xff\xd8\xff\xe0jpeg-fixture\xff\xd9"


@pytest.fixture(autouse=True)
def isolate_ai_settings(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    settings.CLOUDFLARE_ACCOUNT_ID = "test-account"
    settings.CLOUDFLARE_API_TOKEN = "private-inference-token"
    settings.CLOUDFLARE_ANALYTICS_TOKEN = "private-analytics-token"
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def upstream(monkeypatch):
    post = Mock(side_effect=AssertionError("Unexpected call to Cloudflare"))
    monkeypatch.setattr(cloudflare.httpx, "post", post)
    return post


def authenticated_client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
    return client


@pytest.fixture
def api(make_user):
    return authenticated_client(make_user("student"))


def upstream_response(data, status_code=200):
    return httpx.Response(
        status_code, json=data, request=httpx.Request("POST", cloudflare.API_ROOT)
    )


def generated_image_response():
    return upstream_response(
        {"success": True, "result": {"image": base64.b64encode(JPEG).decode("ascii")}}
    )


@pytest.mark.parametrize("header", [{}, {"HTTP_AUTHORIZATION": "Bearer invalid"}])
def test_routes_require_jwt(header, upstream):
    client = APIClient()
    assert reverse("ai:generate") == "/api/generate"
    assert reverse("ai:usage") == "/api/usage"
    assert (
        client.post("/api/generate", PAYLOAD, format="json", **header).status_code
        == 401
    )
    assert client.get("/api/usage", **header).status_code == 401
    upstream.assert_not_called()


def test_generation_and_per_user_rate_limit(api, make_user, monkeypatch, upstream):
    monkeypatch.setattr(
        GenerateImageThrottle, "THROTTLE_RATES", {"ai_generate": "1/min"}
    )
    upstream.side_effect = None
    upstream.return_value = generated_image_response()
    response = api.post("/api/generate", PAYLOAD, format="json")
    assert response.status_code == 200
    assert response.json() == {
        "image": "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
    }
    assert upstream.call_args.kwargs["json"] == PAYLOAD

    limited = api.post("/api/generate", PAYLOAD, format="json")
    assert limited.status_code == 429
    assert int(limited["Retry-After"]) > 0
    assert upstream.call_count == 1

    another_user = authenticated_client(make_user("student"))
    assert another_user.post("/api/generate", PAYLOAD, format="json").status_code == 200
    assert upstream.call_count == 2


def test_usage_returns_frontend_contract(api, upstream):
    upstream.side_effect = None
    upstream.return_value = upstream_response(
        {
            "data": {
                "viewer": {
                    "accounts": [
                        {
                            "aiInferenceAdaptiveGroups": [
                                {
                                    "dimensions": {"modelId": "flux"},
                                    "count": 2,
                                    "sum": {"totalNeurons": 50.5},
                                }
                            ]
                        }
                    ]
                }
            }
        }
    )
    before = datetime.now(UTC).date().isoformat()
    response = api.get("/api/usage")
    after = datetime.now(UTC).date().isoformat()

    assert response.status_code == 200
    data = response.json()
    assert data["date"] in (before, after)
    assert f'date_geq: "{data["date"]}"' in upstream.call_args.kwargs["json"]["query"]
    assert data == {
        "date": data["date"],
        "used": 50.5,
        "limit": 10000,
        "remaining": 9949.5,
        "percent": pytest.approx(0.505),
        "requests": 2,
        "averagePerRequest": 25.25,
        "models": [{"name": "flux", "requests": 2, "neurons": 50.5}],
    }


@pytest.mark.parametrize(
    "body",
    [
        [],
        None,
        {},
        {"prompt": "x"},
        {"steps": 2},
        {"prompt": 1, "steps": 2},
        {"prompt": " \t\n", "steps": 2},
        {"prompt": "🎨" * 2049, "steps": 2},
        {"prompt": "\ud800", "steps": 2},
        {"prompt": "x", "steps": "2"},
        {"prompt": "x", "steps": 2.0},
        {"prompt": "x", "steps": True},
        {"prompt": "x", "steps": 3},
    ],
)
def test_invalid_generation_input_is_rejected(api, body, upstream):
    response = api.post(
        "/api/generate", json.dumps(body), content_type="application/json"
    )
    assert response.status_code == 400
    assert "error" in response.json()
    upstream.assert_not_called()


def test_invalid_and_oversized_json_are_rejected(api, upstream):
    malformed = api.post("/api/generate", "{broken", content_type="application/json")
    oversized = api.post(
        "/api/generate", b" " * (MAX_JSON_BYTES + 1), content_type="application/json"
    )
    assert malformed.status_code == 400
    assert oversized.status_code == 413
    upstream.assert_not_called()


def test_exact_prompt_length_limit_is_accepted(api, upstream):
    upstream.side_effect = None
    upstream.return_value = generated_image_response()
    prompt = "🎨" * 2048
    assert (
        api.post(
            "/api/generate", {"prompt": prompt, "steps": 2}, format="json"
        ).status_code
        == 200
    )
    assert upstream.call_args.kwargs["json"]["prompt"] == prompt


def test_provider_errors_do_not_expose_private_data(api, upstream, caplog):
    upstream.side_effect = None
    upstream.return_value = upstream_response(
        {
            "success": False,
            "errors": [{"message": "private-inference-token hidden-project-prompt"}],
        },
        status_code=502,
    )
    response = api.post(
        "/api/generate", {"prompt": "hidden-project-prompt", "steps": 2}, format="json"
    )
    assert response.status_code == 502
    assert response.json() == {"error": "Не удалось сгенерировать изображение"}
    for private in ("private-inference-token", "hidden-project-prompt"):
        assert private not in response.content.decode()
        assert private not in caplog.text


def test_missing_settings_only_disable_the_affected_operation(api, settings, upstream):
    settings.CLOUDFLARE_ANALYTICS_TOKEN = ""
    response = api.get("/api/usage")
    assert response.status_code == 503
    assert "error" in response.json()
    upstream.assert_not_called()

    upstream.side_effect = None
    upstream.return_value = generated_image_response()
    assert api.post("/api/generate", PAYLOAD, format="json").status_code == 200

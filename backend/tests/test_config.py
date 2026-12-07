import pytest
from fastapi.testclient import TestClient

from app.config import load_models_config
from app.main import app


def test_every_preset_fills_every_tier_and_has_prices() -> None:
    config = load_models_config()
    for provider_name, provider in config.providers.items():
        for preset_name, tiers in provider.presets.items():
            assert set(tiers) == {"fast", "balanced", "smart"}, (provider_name, preset_name)
            for model in tiers.values():
                assert model in provider.prices, f"{provider_name}/{model} has no price"


def test_model_for_returns_pinned_model() -> None:
    config = load_models_config()
    assert config.model_for("smart", "anthropic", "balanced") == "claude-opus-5-5"


def test_model_for_unknown_preset_raises() -> None:
    config = load_models_config()
    with pytest.raises(ValueError):
        config.model_for("fast", "anthropic", "does-not-exist")


def test_health_endpoint_does_not_leak_keys() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "anthropic_api_key" not in body

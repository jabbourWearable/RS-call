"""CR-1 security hotfix — the test-only ``calls_test`` router (raw, mostly
UNAUTHENTICATED call / transcription / AI endpoints) must be mounted ONLY when
``ENV == "dev"``.

In any other environment the routes must be absent from the app's router table
and OpenAPI schema, so a production deployment can never reach them (they can
place real outbound PSTN calls and dump any tenant's transcripts).

Pure wiring test — no DB, no network. We reload ``app.core.config`` +
``app.main`` with ``ENV`` flipped and inspect the resulting route table.
"""
import importlib
import os

import pytest

import app.core.config as config_module
import app.main as main_module

# Every endpoint in calls_test.router lives under this prefix; they must all
# appear/disappear together with the gate.
TEST_ROUTER_PREFIX = "/api/v1/calls/test"


def _app_paths_for_env(monkeypatch, env_value):
    """Reload config + app with ENV=env_value and return the app's route paths."""
    monkeypatch.setenv("ENV", env_value)
    importlib.reload(config_module)
    importlib.reload(main_module)
    assert config_module.settings.ENV == env_value
    return {getattr(route, "path", "") for route in main_module.app.routes}


@pytest.fixture
def restore_app_modules():
    """Restore the original ENV and reload config + main back to their on-disk
    (default) state, so flipping ENV here can never leak a prod-gated app into
    the rest of the test session — even if an assertion fails."""
    original_env = os.environ.get("ENV")
    yield
    if original_env is None:
        os.environ.pop("ENV", None)
    else:
        os.environ["ENV"] = original_env
    importlib.reload(config_module)
    importlib.reload(main_module)


@pytest.mark.parametrize("env_value", ["prod", "production", "staging", ""])
def test_test_router_absent_when_not_dev(monkeypatch, restore_app_modules, env_value):
    paths = _app_paths_for_env(monkeypatch, env_value)
    leaked = {p for p in paths if p.startswith(TEST_ROUTER_PREFIX)}
    assert not leaked, f"calls_test routes leaked with ENV={env_value!r}: {sorted(leaked)}"


def test_test_router_present_in_dev(monkeypatch, restore_app_modules):
    paths = _app_paths_for_env(monkeypatch, "dev")
    mounted = {p for p in paths if p.startswith(TEST_ROUTER_PREFIX)}
    # Guard against a gate that hides the routes everywhere (a false "fix").
    assert mounted, "expected calls_test routes to be mounted when ENV == 'dev'"
    # The specific toll-fraud endpoint CR-1 called out must be the one gated.
    assert f"{TEST_ROUTER_PREFIX}/create-call" in mounted

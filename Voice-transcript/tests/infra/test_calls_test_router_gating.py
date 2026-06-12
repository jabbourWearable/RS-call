"""CR-1 hotfix + ENV hardening — the test-only ``calls_test`` router (raw,
mostly UNAUTHENTICATED call / transcription / AI endpoints) must be mounted ONLY
when the app runs in development.

After the ENV hardening the environment discriminator is strict: ``ENV`` is
exactly ``"dev"`` or ``"prod"``, defaults to ``"prod"`` when unset/empty, and any
other value is rejected at startup. So the router must be:

  * ABSENT for ``"prod"`` and for empty (→ prod) — no production path,
  * PRESENT (incl. the ``create-call`` toll-fraud endpoint) for ``"dev"``,
  * and an unrecognised ENV must make the app refuse to start — never fall open.

Pure wiring test — no DB, no network. We reload ``app.core.config`` + ``app.main``
with ``ENV`` flipped and inspect the resulting route table.
"""
import importlib
import os

import pytest
from pydantic import ValidationError

import app.core.config as config_module
import app.main as main_module

TEST_ROUTER_PREFIX = "/api/v1/calls/test"


def _reload_with_env(env_value):
    if env_value is None:
        os.environ.pop("ENV", None)
    else:
        os.environ["ENV"] = env_value
    importlib.reload(config_module)
    importlib.reload(main_module)


def _app_paths():
    return {getattr(route, "path", "") for route in main_module.app.routes}


@pytest.fixture
def restore_app_modules():
    """Reload config + main back to their on-disk (ENV from .env) state so
    flipping ENV here can never leak a prod-gated or broken app into the rest of
    the session — even if an assertion or a reload raises."""
    original_env = os.environ.get("ENV")
    yield
    if original_env is None:
        os.environ.pop("ENV", None)
    else:
        os.environ["ENV"] = original_env
    importlib.reload(config_module)
    importlib.reload(main_module)


@pytest.mark.parametrize("env_value", ["prod", "PROD", "", "test", "TEST"])
def test_router_absent_outside_dev(restore_app_modules, env_value):
    # Only an explicit "dev" mounts the router. "" → safe default prod; "test"
    # (CI) is fail-closed. The security invariant is `not is_dev`, so assert that.
    _reload_with_env(env_value)
    assert config_module.settings.is_dev is False
    leaked = {p for p in _app_paths() if p.startswith(TEST_ROUTER_PREFIX)}
    assert not leaked, f"calls_test routes leaked with ENV={env_value!r}: {sorted(leaked)}"


def test_router_present_in_dev(restore_app_modules):
    _reload_with_env("dev")
    assert config_module.settings.is_dev is True
    mounted = {p for p in _app_paths() if p.startswith(TEST_ROUTER_PREFIX)}
    assert mounted, "expected calls_test routes to be mounted when ENV == 'dev'"
    # The specific toll-fraud endpoint CR-1 called out must be among them.
    assert f"{TEST_ROUTER_PREFIX}/create-call" in mounted


@pytest.mark.parametrize("bad", ["staging", "production", "garbage"])
def test_unknown_env_refuses_to_start(restore_app_modules, bad):
    # A misconfigured ENV must fail loudly at config load — never fall open to a
    # state where the router's presence is ambiguous.
    os.environ["ENV"] = bad
    with pytest.raises(ValidationError):
        importlib.reload(config_module)

"""ENV hardening — the runtime-environment discriminator must be safe-by-default
and strictly validated, so a misconfigured deploy can never silently disable a
security control (the calls_test router gate, or Twilio signature / account
enforcement).

Hermetic unit tests: every Settings is built with ``_env_file=None`` and dummy
required fields and ``ENV`` cleared from the OS environment, so the repo's
``.env`` (which sets ``ENV=dev``) cannot mask the real default.
"""
import pytest
from pydantic import ValidationError

from app.core.config import Settings

# Mandatory Settings fields (those with no default), with dummy values so we can
# construct Settings in isolation from any .env file. Kept in sync with
# app/core/config.py — a new required field here is a deliberate canary.
_REQUIRED = {
    "BASE_URL": "http://localhost:8000",
    "TWILIO_ACCOUNT_SID": "AC_test",
    "TWILIO_AUTH_TOKEN": "tok",
    "FROM_NUMBER": "+10000000000",
    "AWS_ACCESS_KEY_ID": "x",
    "AWS_SECRET_ACCESS_KEY": "y",
    "AWS_REGION": "us-east-1",
    "AWS_S3_BUCKET": "bucket",
    "DATABASE_URL": "postgresql+asyncpg://u:p@localhost/db",
    "SECRET_KEY": "s",
    "REFRESH_SECRET_KEY": "r",
    "TWILIO_API_KEY": "k",
    "TWILIO_API_SECRET": "sec",
    "TWILIO_TWIML_APP_SID": "AP_test",
}


def _settings(**overrides):
    # _env_file=None ignores the on-disk .env; init kwargs satisfy required fields.
    return Settings(_env_file=None, **{**_REQUIRED, **overrides})


@pytest.fixture(autouse=True)
def _no_os_env(monkeypatch):
    # OS env wins over the field default, so clear ENV to test the real default.
    monkeypatch.delenv("ENV", raising=False)


def test_default_is_prod_when_unset():
    s = _settings()
    assert s.ENV == "prod"
    assert s.is_prod is True
    assert s.is_dev is False


def test_empty_string_falls_back_to_prod():
    s = _settings(ENV="")
    assert s.ENV == "prod"
    assert s.is_prod is True


@pytest.mark.parametrize("raw,expected", [
    ("dev", "dev"), ("DEV", "dev"), ("  dev ", "dev"), ("Dev", "dev"),
    ("prod", "prod"), ("PROD", "prod"), (" prod", "prod"),
    ("test", "test"), ("TEST", "test"), ("  test ", "test"),
])
def test_normalizes_case_and_whitespace(raw, expected):
    s = _settings(ENV=raw)
    assert s.ENV == expected
    assert s.is_dev == (expected == "dev")
    assert s.is_prod == (expected == "prod")


def test_test_env_is_valid_and_fail_closed():
    # CI runs under ENV=test; it must be accepted but stay fail-closed — it must
    # NOT open dev-only surfaces (is_dev False) and is not production (is_prod False).
    s = _settings(ENV="test")
    assert s.ENV == "test"
    assert s.is_dev is False
    assert s.is_prod is False


@pytest.mark.parametrize("bad", [
    "staging", "production", "development", "prd", "qa", "true", "1", "local",
])
def test_unknown_value_is_rejected_at_construction(bad):
    with pytest.raises(ValidationError):
        _settings(ENV=bad)

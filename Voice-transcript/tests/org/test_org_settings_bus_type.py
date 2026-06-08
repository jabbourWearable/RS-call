"""Unit tests for bus_type validation on the org-settings update schema (T027).

Pure unit tests on the Pydantic model — no DB — verifying feature 036's
constrained value space at the API boundary (contracts/org-settings.md). The
end-to-end PATCH/GET behavior is covered by the integration suite (which shares
the platform-admin registration harness).
"""
import pytest
from pydantic import ValidationError

from app.api.v1.org_phone_numbers import OrgSettingsUpdateRequest


@pytest.mark.parametrize(
    "value,expected",
    [
        ("Real Estate", "real_estate"),  # legacy/seed spelling → canonical
        ("realstate", "real_estate"),
        ("agency", "agency"),
        ("Agency", "agency"),
        ("real_estate", "real_estate"),
        ("other", "other"),
        ("something unknown", "other"),  # unrecognized string → other
    ],
)
def test_bus_type_normalized(value, expected):
    assert OrgSettingsUpdateRequest(bus_type=value).bus_type == expected


def test_bus_type_none_means_no_change():
    assert OrgSettingsUpdateRequest(bus_type=None).bus_type is None
    assert OrgSettingsUpdateRequest().bus_type is None


def test_bus_type_non_string_rejected():
    with pytest.raises(ValidationError):
        OrgSettingsUpdateRequest(bus_type=["real_estate"])  # non-string → 422

"""Unit tests for app.core.business_types (feature 036, T004).

Pure unit tests — no DB, no network. Verifies the canonical value space and the
legacy-mapping rules that drive the API validation and the data migration
(spec FR-003 / data-model.md §1).
"""
import pytest

from app.core import business_types
from app.core.business_types import BusinessType


@pytest.mark.parametrize(
    "value,expected",
    [
        # canonical values round-trip
        ("agency", BusinessType.AGENCY),
        ("real_estate", BusinessType.REAL_ESTATE),
        ("other", BusinessType.OTHER),
        # real-estate aliases (incl. the seed value "Real Estate" and Hebrew)
        ("Real Estate", BusinessType.REAL_ESTATE),
        ("real estate", BusinessType.REAL_ESTATE),
        ("realstate", BusinessType.REAL_ESTATE),
        ("realestate", BusinessType.REAL_ESTATE),
        ("  REAL ESTATE  ", BusinessType.REAL_ESTATE),
        ("נדל\"ן", BusinessType.REAL_ESTATE),
        ("נדלן", BusinessType.REAL_ESTATE),
        # agency aliases
        ("Agency", BusinessType.AGENCY),
        ("סוכנות", BusinessType.AGENCY),
        # unknown / empty / None → OTHER (safe default)
        ("something else", BusinessType.OTHER),
        ("", BusinessType.OTHER),
        ("   ", BusinessType.OTHER),
        (None, BusinessType.OTHER),
    ],
)
def test_normalize(value, expected):
    assert business_types.normalize(value) == expected


def test_normalize_passthrough_enum():
    assert business_types.normalize(BusinessType.REAL_ESTATE) is BusinessType.REAL_ESTATE


@pytest.mark.parametrize(
    "value,expected",
    [
        ("real_estate", True),
        ("Real Estate", True),
        ("נדלן", True),
        ("agency", False),
        ("other", False),
        ("", False),
        (None, False),
    ],
)
def test_is_real_estate(value, expected):
    assert business_types.is_real_estate(value) is expected


def test_canonical_values():
    assert {bt.value for bt in BusinessType} == {"agency", "real_estate", "other"}

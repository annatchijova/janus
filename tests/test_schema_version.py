"""Tests del schema version registry."""
import pytest
from backend.app.core.schema_version import (
    SchemaVersion,
    SchemaVersionError,
    check_compatibility,
    get_current,
    DIUCP_SPEC_VERSION,
)


def test_parse_major_minor():
    v = SchemaVersion.parse("1.0")
    assert v == SchemaVersion(1, 0, 0)


def test_parse_semver():
    v = SchemaVersion.parse("1.3.2")
    assert v == SchemaVersion(1, 3, 2)


def test_parse_invalido():
    with pytest.raises(ValueError):
        SchemaVersion.parse("1")
    with pytest.raises(ValueError):
        SchemaVersion.parse("a.b.c")
    with pytest.raises(ValueError):
        SchemaVersion.parse("1.2.3.4")


def test_str_representation():
    assert str(SchemaVersion(1, 0, 0)) == "1.0.0"
    assert str(SchemaVersion(2, 3)) == "2.3.0"


def test_backward_compatibility_same_major():
    engine = SchemaVersion(1, 3, 0)
    assert engine.is_compatible_with(SchemaVersion(1, 0, 0), "backward")
    assert engine.is_compatible_with(SchemaVersion(1, 2, 5), "backward")
    assert engine.is_compatible_with(SchemaVersion(1, 3, 0), "backward")


def test_backward_compat_engine_behind_producer():
    """Engine 1.0 cannot read data produced at 1.3 (producer is ahead)."""
    engine = SchemaVersion(1, 0, 0)
    assert not engine.is_compatible_with(SchemaVersion(1, 3, 0), "backward")


def test_backward_compat_different_major():
    engine = SchemaVersion(1, 5, 0)
    assert not engine.is_compatible_with(SchemaVersion(2, 0, 0), "backward")


def test_strict_exact_match():
    v = SchemaVersion(1, 0, 0)
    assert v.is_compatible_with(SchemaVersion(1, 0, 0), "strict")
    assert not v.is_compatible_with(SchemaVersion(1, 0, 1), "strict")
    assert not v.is_compatible_with(SchemaVersion(1, 1, 0), "strict")


def test_hybrid_one_major_behind():
    engine = SchemaVersion(2, 0, 0)
    assert engine.is_compatible_with(SchemaVersion(1, 5, 0), "hybrid")
    assert not engine.is_compatible_with(SchemaVersion(0, 9, 0), "hybrid")


def test_ordering():
    assert SchemaVersion(1, 0, 0) < SchemaVersion(1, 1, 0)
    assert SchemaVersion(1, 1, 0) < SchemaVersion(2, 0, 0)
    assert SchemaVersion(1, 0, 1) > SchemaVersion(1, 0, 0)


def test_check_compatibility_diucp_strict():
    """diucp_spec uses strict mode — only exact version accepted."""
    check_compatibility("diucp_spec", DIUCP_SPEC_VERSION)  # current version passes
    with pytest.raises(SchemaVersionError):
        check_compatibility("diucp_spec", "0.9.0")


def test_check_compatibility_case_backward():
    """case schema uses backward mode."""
    check_compatibility("case", "1.0.0")  # passes
    with pytest.raises(SchemaVersionError):
        check_compatibility("case", "2.0.0")


def test_check_compatibility_unknown_schema():
    with pytest.raises(KeyError):
        check_compatibility("nonexistent_schema", "1.0.0")


def test_get_current_returns_version():
    v = get_current("case")
    assert isinstance(v, SchemaVersion)
    assert v.major == 1

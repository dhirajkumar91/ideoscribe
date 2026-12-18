import pytest
from pydantic import ValidationError

from research_core.schemas.research_gap import (
    GapDiscoveryConfig,
    MultiDimensionalConfig,
    ResearchGapConfig,
)


def test_gap_discovery_defaults():
    config = GapDiscoveryConfig()

    assert config.enabled is True
    assert config.selection_mode == "all"
    assert len(config.dimensions) > 0


def test_gap_discovery_rejects_empty_custom_dimensions():
    with pytest.raises(ValidationError):
        GapDiscoveryConfig(
            selection_mode="custom",
            dimensions=[],
        )


def test_gap_discovery_rejects_unknown_dimension():
    with pytest.raises(ValidationError):
        GapDiscoveryConfig(
            selection_mode="custom",
            dimensions=["unknown_dimension"],
        )


def test_multi_dimensional_requires_two_dimensions():
    with pytest.raises(ValidationError):
        MultiDimensionalConfig(
            enabled=True,
            strategy="manual",
            combinations=[["architectural"]],
        )


def test_multi_dimensional_rejects_duplicate_dimensions():
    with pytest.raises(ValidationError):
        MultiDimensionalConfig(
            enabled=True,
            strategy="manual",
            combinations=[["architectural", "architectural"]],
        )


def test_research_gap_config_defaults():
    config = ResearchGapConfig()

    assert config.minimum_gap_target == 4
    assert config.gap_discovery.enabled is True


def test_manual_multi_dimensional_config_requires_combinations():
    with pytest.raises(ValidationError):
        ResearchGapConfig(
            multi_dimensional_investigation={
                "enabled": True,
                "strategy": "manual",
                "combinations": [],
            }
        )
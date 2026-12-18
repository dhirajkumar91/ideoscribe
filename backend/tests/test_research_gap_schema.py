import pytest

from pydantic import ValidationError

from research_core.schemas.research_gap import (
    ResearchGapConfig,
    RESEARCH_DIMENSIONS,
)


def test_default_dimensions():
    from research_core.schemas.research_gap import GapDiscoveryConfig

    config = GapDiscoveryConfig()

    assert len(config.dimensions) == 12


def test_duplicate_dimensions_removed():
    from research_core.schemas.research_gap import GapDiscoveryConfig

    config = GapDiscoveryConfig(
        dimensions=["architectural", "dataset", "architectural"]
    )

    assert config.dimensions == ["architectural", "dataset"]


def test_invalid_dimension_rejected():
    from research_core.schemas.research_gap import GapDiscoveryConfig

    with pytest.raises(ValidationError):
        GapDiscoveryConfig(
            dimensions=["invalid_dimension"]
        )


def test_manual_strategy_requires_combinations():
    with pytest.raises(ValidationError):
        ResearchGapConfig(
            gap_discovery={
                "enabled": True,
                "dimensions": ["architectural", "dataset"],
            },
            multi_dimensional_investigation={
                "enabled": True,
                "strategy": "manual",
                "combinations": [],
            },
        )


def test_valid_manual_configuration():
    config = ResearchGapConfig(
        gap_discovery={
            "enabled": True,
            "dimensions": ["architectural", "dataset"],
        },
        multi_dimensional_investigation={
            "enabled": True,
            "strategy": "manual",
            "combinations": [
                ["architectural", "dataset"]
            ],
        },
    )

    assert config.minimum_gap_target == 4
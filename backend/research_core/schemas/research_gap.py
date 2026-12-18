
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


RESEARCH_DIMENSIONS = {
    "architectural": "Architectural",
    "algorithmic": "Algorithmic / Model",
    "methodological": "Methodological",
    "dataset": "Dataset / Data",
    "evaluation": "Evaluation / Benchmarking",
    "scalability": "Scalability / Performance",
    "security": "Security / Privacy",
    "explainability": "Explainability / Fairness",
    "application": "Application / Domain",
    "theoretical": "Theoretical / Conceptual",
    "integration": "Integration / Interoperability",
    "reproducibility": "Reproducibility / Validation",
}


class GapDiscoveryConfig(BaseModel):
    enabled: bool = True

    dimensions: list[str] = Field(
        default_factory=lambda: list(RESEARCH_DIMENSIONS.keys())
    )

    selection_mode: Literal["all", "custom"] = "all"

    @field_validator("dimensions")
    @classmethod
    def validate_dimensions(cls, dimensions):
        if not dimensions:
            raise ValueError("Select at least one research dimension.")

        unknown = [
            dimension
            for dimension in dimensions
            if dimension not in RESEARCH_DIMENSIONS
        ]

        if unknown:
            raise ValueError(f"Unknown research dimensions: {unknown}")

        return list(dict.fromkeys(dimensions))


class MultiDimensionalConfig(BaseModel):
    enabled: bool = True

    strategy: Literal["automatic", "manual"] = "automatic"

    combinations: list[list[str]] = Field(default_factory=list)

    @field_validator("combinations")
    @classmethod
    def validate_combinations(cls, combinations):
        for combination in combinations:
            if len(combination) < 2:
                raise ValueError(
                    "Each combination must contain at least two dimensions."
                )

            if len(combination) != len(set(combination)):
                raise ValueError(
                    "Duplicate dimensions are not allowed in a combination."
                )

            unknown = set(combination) - set(RESEARCH_DIMENSIONS)

            if unknown:
                raise ValueError(
                    f"Unknown dimensions: {sorted(unknown)}"
                )

        return combinations


class ResearchGapConfig(BaseModel):


    gap_discovery: GapDiscoveryConfig = Field(
        default_factory=GapDiscoveryConfig
    )

    multi_dimensional_investigation: MultiDimensionalConfig = Field(
        default_factory=MultiDimensionalConfig
    )

    minimum_gap_target: int = Field(default=4, ge=1, le=100)

    @model_validator(mode="after")
    def validate_configuration(self):
        discovery = self.gap_discovery
        multi = self.multi_dimensional_investigation

        if multi.strategy == "manual" and multi.enabled:
            if not multi.combinations:
                raise ValueError(
                    "Manual strategy requires at least one combination."
                )

            selected = set(discovery.dimensions)

            for combination in multi.combinations:
                invalid = set(combination) - selected

                if invalid:
                    raise ValueError(
                        "Combinations contain unselected dimensions: "
                        f"{sorted(invalid)}"
                    )

        return self

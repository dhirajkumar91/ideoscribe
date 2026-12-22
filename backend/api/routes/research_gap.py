import json
import os

from pathlib import Path

from fastapi import APIRouter, HTTPException

from api.schemas.research_gap import (
    ResearchGapConfig,
    RESEARCH_DIMENSIONS,
)


router = APIRouter()

# Settings that come with the code: backend/research_gap_config.json
BUNDLED_CONFIG_FILE = (
    Path(__file__).resolve().parents[2]
    / "research_gap_config.json"
)

# Where changes are saved. The live site sets this to a folder that is kept
# when the app is updated.
CONFIG_FILE = Path(os.getenv("RESEARCH_GAP_CONFIG_FILE") or BUNDLED_CONFIG_FILE)


DEFAULT_CONFIG = {
    "gap_discovery": {
        "enabled": True,
        "dimensions": list(RESEARCH_DIMENSIONS.keys()),
        "selection_mode": "all",
    },
    "multi_dimensional_investigation": {
        "enabled": True,
        "strategy": "automatic",
        "combinations": [],
    },
    "minimum_gap_target": 4,
}


# --------------------------------------------------
# GET CURRENT CONFIGURATION
# --------------------------------------------------

@router.get("/config")
def get_research_gap_config():

    try:
        config_file = CONFIG_FILE if CONFIG_FILE.exists() else BUNDLED_CONFIG_FILE

        if not config_file.exists():
            return DEFAULT_CONFIG

        with open(config_file, "r", encoding="utf-8") as file:
            config = json.load(file)

        validated = ResearchGapConfig(**config)

        return validated.model_dump()

    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not load research gap configuration: {error}",
        )


# --------------------------------------------------
# UPDATE CONFIGURATION
# --------------------------------------------------

@router.put("/config")
def update_research_gap_config(config: ResearchGapConfig):

    try:
        # Convert validated Pydantic model into dictionary.
        config_data = config.model_dump()

        # Ensure the directory exists.
        CONFIG_FILE.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        # Atomic file write.
        temporary_file = CONFIG_FILE.with_suffix(".json.tmp")

        with open(temporary_file, "w", encoding="utf-8") as file:
            json.dump(
                config_data,
                file,
                indent=4,
                ensure_ascii=False,
            )

        temporary_file.replace(CONFIG_FILE)

        return {
            "success": True,
            "message": "Research gap configuration updated successfully.",
            "config": config_data,
        }

    except OSError as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not save configuration: {error}",
        )


# --------------------------------------------------
# GET AVAILABLE RESEARCH DIMENSIONS
# --------------------------------------------------

@router.get("/dimensions")
def get_research_dimensions():

    return {
        "total": len(RESEARCH_DIMENSIONS),
        "dimensions": [
            {
                "key": key,
                "label": value,
            }
            for key, value in RESEARCH_DIMENSIONS.items()
        ],
    }
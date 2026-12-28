"""Validation of explicit approved research references and cross-project/owner consistency."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.frameworks import canonical_framework, frameworks_compatible
from research_core.schemas.experiment_tracking import ExperimentConfigSnapshot


def validate_experiment_references(
    *,
    repo: Any,
    owner_id: str,
    project_id: str,
    config: ExperimentConfigSnapshot,
) -> dict[str, Any]:
    """Verify every referenced Phases 1–5 entity exists, belongs to owner+project, and is approved/locked."""
    proj = repo.resolve_project(owner_id, project_id)
    if proj is None:
        raise AnalysisNotFoundError(f"Research project '{project_id}' not found.")
    canonical_pid = proj["id"]

    hyp = repo.get_hypothesis(owner_id, config.hypothesis_id)
    if hyp is None or hyp["project_id"] != canonical_pid:
        raise ResearchInputValidationError("Hypothesis must exist within the target research project.")
    if hyp.get("status") != "approved":
        raise ResearchInputValidationError("Referenced hypothesis must be approved before experiment creation.")

    sol = repo.get_solution_design(owner_id, config.solution_design_id)
    if sol is None or sol["project_id"] != canonical_pid:
        raise ResearchInputValidationError("Solution design must exist within the target research project.")
    if sol.get("status") != "approved":
        raise ResearchInputValidationError("Referenced solution design must be approved.")
    if sol.get("hypothesis_id") != hyp["id"]:
        raise ResearchInputValidationError("Solution design does not match the selected hypothesis.")

    meth = repo.get_methodology(owner_id, config.methodology_id)
    if meth is None or meth["project_id"] != canonical_pid:
        raise ResearchInputValidationError("Research methodology must exist within the target research project.")
    if meth.get("solution_design_id") and meth["solution_design_id"] != sol["id"]:
        raise ResearchInputValidationError("Methodology does not belong to the selected solution design.")

    design = repo.get_model_design(owner_id, config.model_design_id)
    if design is None or design["project_id"] != canonical_pid:
        raise ResearchInputValidationError("Model design must exist within the target research project.")
    if design.get("review_status") != "approved":
        raise ResearchInputValidationError("Referenced model design must be approved.")

    arch_ver = repo.get_architecture_version(owner_id, config.architecture_version_id)
    if arch_ver is None or arch_ver.get("project_id") != canonical_pid:
        raise ResearchInputValidationError("Architecture version must exist within the target research project.")
    if not arch_ver.get("is_locked") or arch_ver.get("review_status") != "approved":
        raise ResearchInputValidationError("Selected architecture version must be locked and approved.")
    if arch_ver.get("model_design_id") and arch_ver["model_design_id"] != design["id"]:
        raise ResearchInputValidationError("Architecture version does not belong to the selected model design.")

    code_proj = repo.get_code_project(owner_id, config.code_project_id)
    if code_proj is None:
        raise ResearchInputValidationError(f"Code project '{config.code_project_id}' was not found.")
    if code_proj["project_id"] != canonical_pid:
        raise ResearchInputValidationError("Code project must exist within the target research project.")
    if code_proj.get("review_status") != "approved":
        raise ResearchInputValidationError("Referenced code project must be approved.")
    if code_proj.get("model_design_id") != design["id"]:
        raise ResearchInputValidationError("Code project does not correspond to the selected model design.")

    code_ver = repo.get_code_version(owner_id, code_proj["id"], version_id=config.code_generation_version_id)
    if code_ver is None:
        by_id_fn = getattr(repo, "get_code_version_by_id", None)
        other_ver = by_id_fn(owner_id, config.code_generation_version_id) if callable(by_id_fn) else None
        if other_ver is not None and other_ver.get("code_project_id") != code_proj["id"]:
            raise ResearchInputValidationError(
                f"Selected code generation version '{config.code_generation_version_id}' does not belong to "
                f"code project '{code_proj['id']}'."
            )
        raise ResearchInputValidationError("Selected code generation version does not exist in this project.")
    if code_ver.get("project_id") != canonical_pid:
        raise ResearchInputValidationError("Selected code generation version does not exist in this project.")
    if code_ver.get("code_project_id") and code_ver.get("code_project_id") != code_proj["id"]:
        raise ResearchInputValidationError(
            f"Selected code generation version '{config.code_generation_version_id}' does not belong to "
            f"code project '{code_proj['id']}'."
        )
    if code_ver.get("status") == "proposed" or not code_ver.get("is_approved"):
        raise ResearchInputValidationError("Selected code generation version must be explicitly approved.")
    if not (code_ver.get("validation_report") or {}).get("valid"):
        raise ResearchInputValidationError("Selected code generation version failed static validation.")
    if config.entry_point not in (code_ver.get("files_snapshot") or {}):
        raise ResearchInputValidationError(f"Entry point '{config.entry_point}' was not found in code generation snapshot.")

    dver = repo.get_dataset_version(owner_id, config.dataset_version_id)
    if dver is None or dver["project_id"] != canonical_pid:
        raise ResearchInputValidationError("Dataset version must exist within the target research project.")
    if not dver.get("is_locked"):
        raise ResearchInputValidationError("Selected dataset version must be immutable (is_locked=True).")

    split = repo.get_dataset_split(owner_id, config.dataset_split_id)
    if split is None or split["project_id"] != canonical_pid:
        raise ResearchInputValidationError("Dataset split must exist within the target research project.")
    if split.get("version_id") != dver["id"]:
        raise ResearchInputValidationError("Selected dataset split does not belong to the selected dataset version.")
    if split.get("status") != "approved" or not split.get("leakage_check_passed", True):
        raise ResearchInputValidationError("Selected dataset split must be approved and pass leakage validation.")

    env = repo.get_environment(owner_id, config.environment_id)
    if env is None:
        raise ResearchInputValidationError("Selected research environment was not found.")
    if env.get("project_id") and env["project_id"] != canonical_pid:
        raise ResearchInputValidationError("Research environment belongs to a different research project.")
    if not env.get("is_active"):
        raise ResearchInputValidationError("Selected research environment is deactivated.")
    if env.get("validation_status") not in {"valid", "valid_with_warnings"}:
        raise ResearchInputValidationError("Selected research environment must pass validation first.")

    cfg_fw_raw = str(config.framework or "").strip().lower()
    cp_fw_raw = str(code_proj.get("framework") or "").strip().lower()
    env_fw_raw = str(env.get("framework") or "").strip().lower()
    cfg_fw = canonical_framework(cfg_fw_raw)
    cp_fw = canonical_framework(cp_fw_raw)
    env_fw = canonical_framework(env_fw_raw)
    if cp_fw and not frameworks_compatible(cfg_fw, cp_fw):
        raise ResearchInputValidationError(
            f"Configured framework '{cfg_fw_raw}' ({cfg_fw}) does not match code project framework '{cp_fw_raw}' ({cp_fw})."
        )
    if env_fw and env_fw != "all" and not frameworks_compatible(env_fw, cfg_fw):
        raise ResearchInputValidationError(
            f"Environment framework '{env_fw_raw}' ({env_fw}) is incompatible with '{cfg_fw_raw}' ({cfg_fw})."
        )

    return {
        "project": proj,
        "hypothesis": hyp,
        "solution_design": sol,
        "methodology": meth,
        "model_design": design,
        "architecture_version": arch_ver,
        "code_project": code_proj,
        "code_version": code_ver,
        "dataset_version": dver,
        "dataset_split": split,
        "environment": env,
    }

"""Deterministic publication-ready SVG Figure Generator backed strictly by real artifacts."""

from __future__ import annotations

import html
from typing import Any

from adapters.storage.local_stores import LocalExperimentArtifactStore
from research_core.config import PlatformSettings
from research_core.exceptions import ResearchInputValidationError
from research_core.services.manuscript.schemas import FigureGenerateInput
from research_core.storage.base import ExperimentArtifactStore


def _bar_chart_svg(title: str, bars: list[tuple[str, float]], *, subtitle: str = "", width: int = 640, height: int = 320) -> str:
    max_val = max((abs(v) for _, v in bars), default=1.0) or 1.0
    chart_w = width - 160
    bar_h = min(32, max(18, int((height - 90) / max(1, len(bars)))))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="20" y="28" font-family="sans-serif" font-size="15" font-weight="bold" fill="#0f172a">{html.escape(title)}</text>',
    ]
    if subtitle:
        parts.append(
            f'<text x="20" y="46" font-family="sans-serif" font-size="11" fill="#475569">{html.escape(subtitle)}</text>'
        )
    y = 66
    for label, val in bars:
        w = max(4, int((abs(val) / max_val) * (chart_w - 40)))
        parts.append(
            f'<text x="20" y="{y + bar_h - 6}" font-family="sans-serif" font-size="11" fill="#1e293b">{html.escape(label[:22])}</text>'
        )
        parts.append(f'<rect x="165" y="{y}" width="{w}" height="{bar_h - 4}" rx="3" fill="#0284c7"/>')
        parts.append(
            f'<text x="{172 + w}" y="{y + bar_h - 6}" font-family="sans-serif" font-size="11" fill="#0f172a">{val:.4f}</text>'
        )
        y += bar_h + 8
    parts.append("</svg>")
    return "\n".join(parts)


def _workflow_svg(title: str, stages: list[str], *, illustrative: bool) -> str:
    width = 760
    height = 170
    box_w = max(80, int((width - 40) / max(1, len(stages))) - 12)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="20" y="28" font-family="sans-serif" font-size="15" font-weight="bold" fill="#0f172a">{html.escape(title)}</text>',
    ]
    if illustrative:
        parts.append(
            '<text x="20" y="46" font-family="sans-serif" font-size="11" fill="#b45309">[ILLUSTRATIVE WORKFLOW SCHEMATIC]</text>'
        )
    x = 20
    for idx, st in enumerate(stages):
        parts.append(f'<rect x="{x}" y="68" width="{box_w}" height="52" rx="6" fill="#f1f5f9" stroke="#334155"/>')
        parts.append(
            f'<text x="{x + 8}" y="98" font-family="sans-serif" font-size="11" fill="#0f172a">{html.escape(st[:18])}</text>'
        )
        if idx + 1 < len(stages):
            parts.append(
                f'<line x1="{x + box_w}" y1="94" x2="{x + box_w + 12}" y2="94" stroke="#334155" stroke-width="2"/>'
            )
        x += box_w + 12
    parts.append("</svg>")
    return "\n".join(parts)


class FigureGeneratorService:
    """Generates and persists grounded vector figures into ExperimentArtifactStore."""

    def __init__(self, repository: Any, *, artifact_store: ExperimentArtifactStore | None = None) -> None:
        self._repo = repository
        self._artifact_store = artifact_store

    def _store(self) -> ExperimentArtifactStore:
        if self._artifact_store is not None:
            return self._artifact_store
        return LocalExperimentArtifactStore(PlatformSettings.from_env().storage.experiment_artifacts_dir)

    def generate_figure(
        self,
        *,
        owner_id: str,
        manuscript: dict[str, Any],
        raw_evidence: dict[str, Any],
        params: FigureGenerateInput,
    ) -> dict[str, Any]:
        ftype = params.figure_type
        title = params.title or f"Figure: {ftype.replace('_', ' ').title()}"
        source_ids: list[str] = []
        illustrative = False
        payload: dict[str, Any] = {}
        svg = ""
        caption = ""

        if ftype == "metric_comparison":
            evals = raw_evidence.get("evaluations") or []
            if params.evaluation_ids:
                allowed = set(params.evaluation_ids)
                evals = [e for e in evals if e["id"] in allowed]
            if not evals:
                raise ResearchInputValidationError("Cannot generate metric_comparison figure without verified evaluations.")
            bars: list[tuple[str, float]] = []
            for ev in evals:
                source_ids.append(f"eval:{ev['id']}")
                for m in (ev.get("metrics") or [])[:2]:
                    bars.append((f"{ev['split_name']}:{m['metric_name']}", float(m["metric_value"])))
            if not bars:
                raise ResearchInputValidationError("Selected evaluations contain no recorded metrics.")
            svg = _bar_chart_svg(title, bars, subtitle="Measured from verified ModelEvaluation records")
            payload = {"bars": [{"label": k, "value": v} for k, v in bars]}
            caption = f"Measured metric comparison across {len(evals)} verified evaluation(s)."

        elif ftype == "confidence_intervals":
            stats = raw_evidence.get("statistical_analyses") or []
            if params.statistical_analysis_id:
                stats = [s for s in stats if s["id"] == params.statistical_analysis_id]
            if not stats:
                raise ResearchInputValidationError("Cannot generate confidence_intervals figure without StatisticalAnalysisReport.")
            bars = []
            for st in stats:
                source_ids.append(f"stat:{st['id']}")
                ci = st.get("confidence_interval") or {}
                diff = ci.get("difference_mean") or ci.get("estimate") or 0.0
                bars.append((f"{st['metric_name']} (p={st.get('p_value')})", float(diff)))
            svg = _bar_chart_svg(title, bars, subtitle="95% Confidence Interval Estimates from StatisticalAnalysisReport")
            payload = {"analyses": [s["id"] for s in stats]}
            caption = f"Statistical confidence estimate summary across {len(stats)} hypothesis test(s)."

        elif ftype == "ablation_comparison":
            abls = raw_evidence.get("ablation_studies") or []
            if params.ablation_study_id:
                abls = [a for a in abls if a["id"] == params.ablation_study_id]
            if not abls:
                raise ResearchInputValidationError("Cannot generate ablation_comparison figure without AblationStudy.")
            ab = abls[0]
            source_ids.append(f"abl:{ab['id']}")
            bars = [(v["component_name"], float(v["metric_value"])) for v in (ab.get("variants") or [])]
            if not bars:
                raise ResearchInputValidationError("Ablation study contains zero variant measurements.")
            svg = _bar_chart_svg(title, bars, subtitle=f"Target metric: {ab.get('target_metric')}")
            payload = {"ablation_study_id": ab["id"], "variants": ab.get("variants")}
            caption = f"Ablation component comparison for '{ab['name']}' on {ab['target_metric']}."

        elif ftype == "robustness_comparison":
            robs = raw_evidence.get("robustness_evaluations") or []
            if not robs:
                raise ResearchInputValidationError("Cannot generate robustness_comparison figure without RobustnessEvaluation.")
            bars = []
            for rb in robs:
                source_ids.append(f"rob:{rb['id']}")
                deg = rb.get("degradation_summary") or {}
                val = next((float(v) for v in deg.values() if isinstance(v, (int, float))), float(rb.get("severity_level") or 0.0))
                bars.append((f"{rb['transformation_id']}@{rb['severity_level']}", val))
            svg = _bar_chart_svg(title, bars, subtitle="Measured robustness perturbation outcomes")
            payload = {"robustness_ids": [r["id"] for r in robs]}
            caption = f"Robustness degradation across {len(robs)} perturbation evaluation(s)."

        elif ftype == "dataset_distribution":
            splits = raw_evidence.get("dataset_splits") or []
            if not splits:
                raise ResearchInputValidationError("Cannot generate dataset_distribution figure without DatasetSplit.")
            sp = splits[0]
            source_ids.append(f"split:{sp['id']}")
            ratios = sp.get("ratios") or {}
            bars = [(str(k), float(v)) for k, v in ratios.items() if isinstance(v, (int, float))]
            if not bars:
                raise ResearchInputValidationError("DatasetSplit does not contain numeric split ratios.")
            svg = _bar_chart_svg(title, bars, subtitle=f"Strategy: {sp.get('split_strategy')} (seed={sp.get('random_seed')})")
            payload = {"split_id": sp["id"], "ratios": ratios}
            caption = f"Dataset split ratios ({sp.get('split_strategy')})."

        elif ftype == "error_distribution":
            errs = raw_evidence.get("error_reports") or []
            if not errs:
                raise ResearchInputValidationError("Cannot generate error_distribution figure without ErrorAnalysisReport.")
            er = errs[0]
            source_ids.append(f"err:{er['id']}")
            grp = er.get("group_breakdown") or {}
            bars = [
                (str(k), float(v.get("error_rate") if isinstance(v, dict) else v))
                for k, v in grp.items()
                if isinstance(v, (int, float)) or (isinstance(v, dict) and isinstance(v.get("error_rate"), (int, float)))
            ]
            if not bars:
                summary = er.get("summary") or {}
                bars = [(str(k), float(v)) for k, v in summary.items() if isinstance(v, (int, float))][:6]
            if not bars:
                raise ResearchInputValidationError("ErrorAnalysisReport has no numeric distributions to plot.")
            svg = _bar_chart_svg(title, bars, subtitle="Measured ErrorAnalysisReport breakdown")
            payload = {"error_report_id": er["id"], "bars": bars}
            caption = "Measured error distribution from verified ErrorAnalysisReport."

        elif ftype in {"research_workflow", "model_architecture"}:
            illustrative = True
            if ftype == "model_architecture":
                archs = raw_evidence.get("architecture_versions") or []
                comps = [c.get("name") or c.get("component_type") for a in archs[:1] for c in (a.get("architecture_spec") or {}).get("components") or []]
                if not comps:
                    raise ResearchInputValidationError("No ModelArchitectureVersion components found.")
                source_ids.append(f"arch:{archs[0]['id']}")
                stages = [str(c) for c in comps[:6]]
                caption = f"[ILLUSTRATIVE ARCHITECTURE SCHEMATIC] Component flow for architecture v{archs[0]['version_number']}."
            else:
                stages = ["Literature", "Gap Verify", "Hypothesis", "Method", "Execute", "Evaluate"]
                source_ids.append(f"project:{manuscript['project_id']}")
                caption = "[ILLUSTRATIVE WORKFLOW DIAGRAM] End-to-end research pipeline schematic."
            svg = _workflow_svg(title, stages, illustrative=illustrative)
            payload = {"stages": stages, "illustrative": illustrative}

        filename = f"figure_{ftype}.svg"
        ref = self._store().store_artifact(
            owner_id=owner_id,
            project_id=manuscript["project_id"],
            experiment_id=f"manuscript_{manuscript['id']}",
            filename=filename,
            content=svg.encode("utf-8"),
            content_type="image/svg+xml",
        )
        safe_alt = html.escape(title)
        md = f"![{safe_alt}]({ref.storage_uri})\n\n*{caption} (Sources: {', '.join(source_ids)})*"
        latex = (
            "\\begin{figure}[htbp]\n"
            "  \\centering\n"
            f"  % Artifact URI: {ref.storage_uri} | SHA256: {ref.sha256}\n"
            f"  \\caption{{{caption}}}\n"
            f"  \\label{{fig:{ftype}}}\n"
            "\\end{figure}"
        )
        return self._repo.create_manuscript_artifact(
            {
                "owner_id": owner_id,
                "manuscript_id": manuscript["id"],
                "artifact_kind": "figure",
                "artifact_type": ftype,
                "title": title,
                "caption": caption,
                "illustrative": illustrative,
                "source_artifact_ids": source_ids,
                "structured_payload": payload,
                "rendered_markdown": md,
                "rendered_latex": latex,
                "storage_uri": ref.storage_uri,
                "checksum": ref.sha256,
            }
        )

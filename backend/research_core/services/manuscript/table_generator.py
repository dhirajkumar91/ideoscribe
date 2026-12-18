"""Publication-ready Table Generator strictly grounded in stored project records."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.manuscript.schemas import TableGenerateInput


def _escape_tex(value: Any) -> str:
    text = str(value if value is not None else "")
    for ch, rep in (("&", "\\&"), ("%", "\\%"), ("_", "\\_"), ("#", "\\#"), ("$", "\\$")):
        text = text.replace(ch, rep)
    return text


def _render_tables(headers: list[str], rows: list[list[Any]], title: str, caption: str, table_type: str) -> tuple[str, str]:
    md_lines = [
        f"**{title}**",
        "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for r in rows:
        md_lines.append("| " + " | ".join(str(cell) for cell in r) + " |")
    md_lines.extend(["", f"*{caption}*"])

    col_spec = "l" * len(headers)
    tex_lines = [
        "\\begin{table}[htbp]",
        "  \\centering",
        f"  \\caption{{{_escape_tex(caption)}}}",
        f"  \\label{{tab:{table_type}}}",
        f"  \\begin{{tabular}}{{{col_spec}}}",
        "    \\hline",
        "    " + " & ".join(_escape_tex(h) for h in headers) + " \\\\",
        "    \\hline",
    ]
    for r in rows:
        tex_lines.append("    " + " & ".join(_escape_tex(c) for c in r) + " \\\\")
    tex_lines.extend(["    \\hline", "  \\end{tabular}", "\\end{table}"])
    return "\n".join(md_lines), "\n".join(tex_lines)


class TableGeneratorService:
    """Generates Markdown + LaTeX tables from real Phase 0-8 metadata without fabrication."""

    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def generate_table(
        self,
        *,
        owner_id: str,
        manuscript: dict[str, Any],
        raw_evidence: dict[str, Any],
        params: TableGenerateInput,
    ) -> dict[str, Any]:
        ttype = params.table_type
        title = params.title or f"Table: {ttype.replace('_', ' ').title()}"
        headers: list[str] = []
        rows: list[list[Any]] = []
        source_ids: list[str] = []

        if ttype == "related_work_comparison":
            papers = raw_evidence.get("papers") or []
            if not papers:
                raise ResearchInputValidationError("Cannot build related_work_comparison table without project papers.")
            headers = ["Paper", "Year", "DOI / Identifier", "Status"]
            for p in papers:
                source_ids.append(f"lit:{p['id']}")
                rows.append([
                    p.get("title") or p.get("filename"),
                    str(p["published_date"])[:4] if p.get("published_date") else "Missing",
                    p.get("doi") or p.get("external_id") or "Missing",
                    p.get("status"),
                ])
        elif ttype == "dataset_statistics":
            dvs = raw_evidence.get("dataset_versions") or []
            splits = raw_evidence.get("dataset_splits") or []
            if not dvs:
                raise ResearchInputValidationError("Cannot build dataset_statistics table without DatasetVersion records.")
            headers = ["Dataset Version", "Status", "Checksum", "Split Strategy"]
            for dv in dvs:
                source_ids.append(f"dsv:{dv['id']}")
                sp = next((s for s in splits if s.get("dataset_version_id") == dv["id"]), None)
                rows.append([
                    f"v{dv['version_number']}",
                    dv["status"],
                    str(dv.get("checksum") or "")[:12],
                    sp.get("split_strategy") if sp else "None",
                ])
        elif ttype == "architecture_specification":
            archs = raw_evidence.get("architecture_versions") or []
            if not archs:
                raise ResearchInputValidationError("Cannot build architecture_specification table without ModelArchitectureVersion.")
            headers = ["Version", "Strategy", "Framework", "Components"]
            for a in archs:
                source_ids.append(f"arch:{a['id']}")
                comps = (a.get("architecture_spec") or {}).get("components") or []
                rows.append([f"v{a['version_number']}", a["strategy"], a["framework"], len(comps)])
        elif ttype == "hyperparameter_configuration":
            meths = raw_evidence.get("methodologies") or []
            if not meths:
                raise ResearchInputValidationError("Cannot build hyperparameter_configuration table without ResearchMethodology.")
            headers = ["Methodology", "Parameter", "Configured Value"]
            for m in meths:
                source_ids.append(f"meth:{m['id']}")
                for k, v in (m.get("hyperparameters") or {}).items():
                    rows.append([f"{m['title']} (v{m['version']})", k, v])
            if not rows:
                raise ResearchInputValidationError("Methodology records contain no hyperparameters.")
        elif ttype in {"main_evaluation_results", "baseline_comparison"}:
            evals = raw_evidence.get("evaluations") or []
            if not evals:
                raise ResearchInputValidationError("Cannot build evaluation table without verified ModelEvaluation records.")
            headers = ["Run ID", "Split", "Final Test", "Samples", "Metric", "Value", "Unit"]
            for ev in evals:
                source_ids.append(f"eval:{ev['id']}")
                for m in ev.get("metrics") or []:
                    rows.append([
                        ev["run_id"][:8],
                        ev["split_name"],
                        "Yes" if ev.get("is_final_test_evaluation") else "No",
                        ev["sample_count"],
                        m["metric_name"],
                        m["metric_value"],
                        m.get("unit") or "-",
                    ])
        elif ttype == "statistical_significance":
            stats = raw_evidence.get("statistical_analyses") or []
            if not stats:
                raise ResearchInputValidationError("Cannot build statistical_significance table without StatisticalAnalysisReport.")
            headers = ["Metric", "Test Method", "p-value", "Adjusted p", "Significant"]
            for st in stats:
                source_ids.append(f"stat:{st['id']}")
                rows.append([
                    st["metric_name"],
                    st["test_method"],
                    st.get("p_value"),
                    st.get("adjusted_p_value"),
                    "Yes" if st.get("statistically_significant") else "No",
                ])
        elif ttype == "ablation_results":
            abls = raw_evidence.get("ablation_studies") or []
            if not abls:
                raise ResearchInputValidationError("Cannot build ablation_results table without AblationStudy.")
            headers = ["Study", "Component Removed/Varied", "Metric Value", "Delta vs Baseline"]
            for ab in abls:
                source_ids.append(f"abl:{ab['id']}")
                for v in ab.get("variants") or []:
                    rows.append([ab["name"], v["component_name"], v["metric_value"], v.get("delta_from_baseline")])
        elif ttype == "robustness_results":
            robs = raw_evidence.get("robustness_evaluations") or []
            if not robs:
                raise ResearchInputValidationError("Cannot build robustness_results table without RobustnessEvaluation.")
            headers = ["Transformation", "Severity", "Degradation Summary"]
            for rb in robs:
                source_ids.append(f"rob:{rb['id']}")
                rows.append([rb["transformation_id"], rb["severity_level"], json.dumps(rb.get("degradation_summary") or {})])

        caption = f"{title}. Sources: {', '.join(sorted(set(source_ids)))}."
        md, latex = _render_tables(headers, rows, title, caption, ttype)
        checksum = hashlib.sha256(json.dumps({"headers": headers, "rows": rows}, sort_keys=True, default=str).encode("utf-8")).hexdigest()
        return self._repo.create_manuscript_artifact(
            {
                "owner_id": owner_id,
                "manuscript_id": manuscript["id"],
                "artifact_kind": "table",
                "artifact_type": ttype,
                "title": title,
                "caption": caption,
                "illustrative": False,
                "source_artifact_ids": sorted(set(source_ids)),
                "structured_payload": {"headers": headers, "rows": rows},
                "rendered_markdown": md,
                "rendered_latex": latex,
                "storage_uri": "",
                "checksum": checksum,
            }
        )

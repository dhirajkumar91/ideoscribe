"""Provider-agnostic Scientific Writing Engine for Phase 9 section drafting and rewriting."""

from __future__ import annotations

from typing import Any

from research_core.providers.llm.base import LLMProvider
from research_core.services.manuscript.schemas import SectionGenerateInput, SectionRewriteInput

_SECTION_SPECS: dict[str, dict[str, Any]] = {
    "abstract": {
        "objective": "Summarize the problem, motivation, proposed method, dataset/protocol, verified results, and main limitations.",
        "categories": ["research_gap", "hypothesis", "methodology", "dataset", "evaluation"],
    },
    "introduction": {
        "objective": "Establish research background, challenges, gap motivation, objectives, and evidence-backed contributions.",
        "categories": ["literature", "research_gap", "hypothesis", "methodology"],
    },
    "related_work": {
        "objective": "Synthesize uploaded literature grouped by direction, comparing methods, datasets, and author-reported limitations.",
        "categories": ["literature", "research_gap"],
    },
    "problem_statement": {
        "objective": "Articulate the verified research gap, contradictory findings, and precise problem definition.",
        "categories": ["research_gap"],
    },
    "research_objectives": {
        "objective": "State researcher-approved hypotheses, measurable variables, assumptions, and validation criteria.",
        "categories": ["hypothesis"],
    },
    "contributions": {
        "objective": "Enumerate concrete solution designs and verified empirical contributions without unsupported novelty claims.",
        "categories": ["methodology", "hypothesis", "evaluation"],
    },
    "methodology": {
        "objective": "Detail dataset, preprocessing, architecture components, training strategy, hyperparameters, baselines, and splits.",
        "categories": ["methodology", "model_architecture", "dataset"],
    },
    "experimental_setup": {
        "objective": "Report exact execution environment hardware/software, framework, dataset versions, approved splits, and seeds.",
        "categories": ["experiment", "dataset", "reproducibility"],
    },
    "results": {
        "objective": "Report measured evaluation metrics, baseline comparisons, and failed/inconclusive runs at exact precision.",
        "categories": ["evaluation", "experiment"],
    },
    "statistical_analysis": {
        "objective": "Present statistical hypothesis tests, p-values, corrections, confidence intervals, effect sizes, and assumptions.",
        "categories": ["statistical", "evaluation"],
    },
    "ablation_study": {
        "objective": "Analyze controlled component-removal variants and report any detected confounders explicitly.",
        "categories": ["ablation", "evaluation"],
    },
    "robustness_analysis": {
        "objective": "Report performance under registered perturbations and observed failure sensitivities.",
        "categories": ["robustness", "error" if False else "evaluation"],
    },
    "discussion": {
        "objective": "Interpret observed results separating observed findings, candidate explanations, open hypotheses, and prior literature.",
        "categories": ["evaluation", "statistical", "literature"],
    },
    "limitations": {
        "objective": "Consolidate limitations from gap verification, datasets, architecture validation, execution, and statistics.",
        "categories": ["research_gap", "dataset", "model_architecture", "evaluation", "statistical"],
    },
    "conclusion": {
        "objective": "Summarize objectives, implemented approach, verified outcomes, limitations, and grounded future work.",
        "categories": ["hypothesis", "evaluation", "research_gap"],
    },
    "references": {
        "objective": "Compile verified bibliography references formatted in the selected citation style.",
        "categories": ["literature"],
    },
    "appendices": {
        "objective": "Document reproducibility manifests, configuration checksums, and immutable artifact identifiers.",
        "categories": ["reproducibility", "implementation", "experiment"],
    },
}


class ScientificWritingEngine:
    """Generates and refines individual manuscript sections grounded strictly in verified evidence."""

    def __init__(self, llm_provider: LLMProvider | None = None) -> None:
        self._llm = llm_provider

    def _deterministic_grounded_draft(
        self,
        *,
        manuscript: dict[str, Any],
        section: dict[str, Any],
        evidence_records: list[dict[str, Any]],
        citations: list[dict[str, Any]],
        raw_evidence: dict[str, Any],
    ) -> tuple[str, list[str]]:
        sec_type = section["section_type"]
        relevant_cats = set((_SECTION_SPECS.get(sec_type) or {}).get("categories") or [])
        relevant = [e for e in evidence_records if e["evidence_type"] in relevant_cats]
        used_ev_ids = [e["evidence_id"] for e in relevant]
        style = manuscript.get("citation_style") or "IEEE"

        evals = raw_evidence.get("evaluations") or []
        runs = raw_evidence.get("experiment_runs") or []
        hyps = raw_evidence.get("hypotheses") or []
        meths = raw_evidence.get("methodologies") or []
        gaps = raw_evidence.get("gap_verifications") or []
        stats = raw_evidence.get("statistical_analyses") or []
        abls = raw_evidence.get("ablation_studies") or []
        robs = raw_evidence.get("robustness_evaluations") or []
        envs = raw_evidence.get("environments") or []
        dvs = raw_evidence.get("dataset_versions") or []
        splits = raw_evidence.get("dataset_splits") or []
        archs = raw_evidence.get("architecture_versions") or []
        repros = raw_evidence.get("reproducibility_manifests") or []

        lines: list[str] = []

        if sec_type == "abstract":
            if not evals:
                lines.append("[PROVISIONAL ABSTRACT — No executed evaluations recorded yet; numeric outcomes omitted.]")
            if gaps:
                lines.append(f"Research problem: {gaps[0].get('gap_description') or gaps[0].get('gap_title')}.")
            elif hyps:
                lines.append(f"Research problem: {hyps[0].get('problem_statement')}.")
            if meths:
                lines.append(f"Proposed method: {meths[0].get('proposed_method')}.")
            if dvs:
                lines.append(f"Dataset version v{dvs[0].get('version_number')} (checksum {str(dvs[0].get('checksum') or '')[:12]}) governs evaluation.")
            if evals:
                best = evals[-1]
                m_str = ", ".join(f"{m['metric_name']}={m['metric_value']}" for m in (best.get("metrics") or [])[:4])
                lines.append(f"Measured evaluation on {best.get('split_name')} split (n={best.get('sample_count')}): {m_str}.")
            if gaps or not stats:
                lines.append("Limitations include unresolved external evidence checks or pending full-scale validation.")

        elif sec_type == "related_work":
            if not citations:
                lines.append("[MISSING: No project papers attached yet for Related Work synthesis.]")
            else:
                lines.append("This section synthesizes the retrieved project literature strictly from verified bibliographic records:")
                for c in citations:
                    meta = c.get("bibliographic_metadata") or {}
                    title = meta.get("title") or c["citation_key"]
                    tag = f"[{c['reference_number']}]" if style in {"IEEE", "ACM"} and c.get("reference_number") else f"\\cite{{{c['citation_key']}}}"
                    missing_note = f" (Missing metadata fields: {', '.join(c['missing_fields'])})" if c.get("missing_fields") else ""
                    lines.append(f"- {title} {tag}{missing_note}.")

        elif sec_type == "methodology":
            if meths:
                m = meths[0]
                lines.append(f"Approved Methodology (v{m.get('version', 1)}): {m.get('proposed_method')}.")
                lines.append(f"Data preprocessing: {m.get('data_preprocessing') or '[MISSING: data_preprocessing]'}.")
                lines.append(f"Dataset split strategy: {m.get('dataset_split_strategy') or '[MISSING: dataset_split_strategy]'}.")
                lines.append(f"Training strategy: {m.get('training_strategy') or '[MISSING: training_strategy]'}.")
                if m.get("hyperparameters"):
                    lines.append(f"Configured hyperparameters: {m['hyperparameters']}.")
                if m.get("baseline_methods"):
                    lines.append(f"Baseline methods: {', '.join(str(b) for b in m['baseline_methods'])}.")
            else:
                lines.append("[MISSING: No approved ResearchMethodology record found.]")
            if archs:
                a = archs[0]
                spec = a.get("architecture_spec") or {}
                lines.append(
                    f"Architecture version v{a.get('version_number')} ({a.get('strategy')}, {a.get('framework')}) "
                    f"comprises {len(spec.get('components') or [])} registered components."
                )

        elif sec_type == "experimental_setup":
            if envs:
                env = envs[0]
                lines.append(
                    f"Environment '{env.get('environment_name')}': OS={env.get('operating_system')}, "
                    f"Python={env.get('python_version')}, framework={env.get('framework')} {env.get('framework_version') or ''}, "
                    f"device={env.get('device_type')} ({env.get('compute_provider')})."
                )
            else:
                lines.append("[MISSING: Verified ResearchEnvironment metadata.]")
            if dvs or splits:
                if dvs:
                    lines.append(f"Dataset Version v{dvs[0].get('version_number')} (checksum={str(dvs[0].get('checksum') or '')[:16]}).")
                if splits:
                    lines.append(f"Approved Split: strategy={splits[0].get('split_strategy')}, ratios={splits[0].get('ratios')}, seed={splits[0].get('random_seed')}.")

        elif sec_type == "results":
            if not evals:
                lines.append("[MISSING: No completed ModelEvaluation records exist yet; experimental metrics cannot be reported.]")
            else:
                for ev in evals:
                    m_str = ", ".join(f"{m['metric_name']}={m['metric_value']}" for m in (ev.get("metrics") or []))
                    split_tag = "final held-out test split" if ev.get("is_final_test_evaluation") else f"{ev.get('split_name')} split"
                    lines.append(
                        f"Evaluation on {split_tag} (n={ev.get('sample_count')}, run_id={ev.get('run_id')}): {m_str}."
                    )
            failed_runs = [r for r in runs if r.get("status") in {"failed", "cancelled", "timed_out"}]
            if failed_runs:
                lines.append(
                    f"Excluded failed/incomplete runs explicitly recorded: {len(failed_runs)} run(s) did not complete successfully."
                )

        elif sec_type == "statistical_analysis":
            if not stats:
                lines.append("[MISSING: No StatisticalAnalysisReport has been executed yet.]")
            else:
                for st in stats:
                    lines.append(
                        f"Metric {st.get('metric_name')} tested with {st.get('test_method')}: "
                        f"p-value={st.get('adjusted_p_value') or st.get('p_value')}, "
                        f"statistically_significant={st.get('statistically_significant')}, "
                        f"confidence_interval={st.get('confidence_interval')}, effect_size={st.get('effect_size')}."
                    )

        elif sec_type == "ablation_study":
            if not abls:
                lines.append("[MISSING: No AblationStudy has been recorded yet.]")
            else:
                for ab in abls:
                    lines.append(f"Ablation study '{ab.get('name')}' evaluated {len(ab.get('variants') or [])} variant(s) on {ab.get('target_metric')}.")
                    if ab.get("confounders_detected"):
                        lines.append(f"Confounder warnings: {', '.join(ab['confounders_detected'])}.")

        elif sec_type == "robustness_analysis":
            if not robs:
                lines.append("[MISSING: No RobustnessEvaluation records exist yet.]")
            else:
                for rb in robs:
                    lines.append(
                        f"Perturbation '{rb.get('transformation_id')}' (severity={rb.get('severity_level')}): {rb.get('degradation_summary')}."
                    )

        elif sec_type == "discussion":
            lines.append("Observed Findings: " + (relevant[0]["content_summary"] if relevant else "[MISSING: Verified experimental evidence.]"))
            lines.append("Candidate Interpretations: Observed metric patterns suggest potential sensitivity to dataset and feature choices, though causal attribution remains constrained without full ablation.")
            lines.append("Hypotheses Requiring Further Testing: Future controlled runs are needed to test generalization beyond currently approved splits.")

        elif sec_type == "limitations":
            if not relevant and not evals:
                lines.append("[MISSING: Limitations await gap verification, dataset, or evaluation inputs.]")
            # Deduplicate overlapping/contradicting papers across historical gap verification reports.
            seen_lim_gaps: set[str] = set()
            for gv in gaps:
                gid = str(gv.get("gap_id") or gv.get("gap_title") or gv.get("id"))
                if gid in seen_lim_gaps:
                    continue
                seen_lim_gaps.add(gid)
                same_gap_reports = [g for g in gaps if str(g.get("gap_id") or g.get("gap_title") or g.get("id")) == gid]
                pot_titles = {
                    str(ge.get("source_title") or "").strip().lower()
                    for g in same_gap_reports
                    for ge in (g.get("evidence") or [])
                    if (ge.get("stance") or ge.get("classification")) == "potentially_solved"
                }
                con_titles = {
                    str(ge.get("source_title") or "").strip().lower()
                    for g in same_gap_reports
                    for ge in (g.get("evidence") or [])
                    if (ge.get("stance") or ge.get("classification")) == "contradicting"
                }
                pot_cnt = len(pot_titles) or max((int(g.get("potentially_solved_count") or 0) for g in same_gap_reports), default=0)
                con_cnt = len(con_titles) or max((int(g.get("contradicting_count") or 0) for g in same_gap_reports), default=0)
                if con_cnt > 0 or pot_cnt > 0:
                    lines.append(
                        f"Gap verification ({gv.get('gap_title')}): {pot_cnt} potentially overlapping prior work(s) "
                        f"and {con_cnt} directly contradicting source(s) were identified across verification reports."
                    )
            for st in stats:
                for lim in st.get("limitations") or []:
                    lines.append(f"Statistical limitation: {lim}")
            if not stats:
                lines.append("Formal statistical significance testing has not yet covered all comparative claims.")

        elif sec_type == "references":
            if not citations:
                lines.append("[MISSING: No citations attached to manuscript.]")
            else:
                for c in citations:
                    lines.append(c.get("formatted_reference") or c["citation_key"])

        elif sec_type == "appendices":
            if repros:
                for rp in repros:
                    lines.append(f"Run {rp.get('run_id')} reproducibility fingerprint={rp.get('fingerprint')} (reproducible={rp.get('is_reproducible')}).")
            else:
                lines.append("[MISSING: No ExperimentReproducibilityManifest records available.]")

        else:
            if relevant:
                seen_summaries: set[str] = set()
                emitted = 0
                for rec in relevant:
                    prov = rec.get("provenance") or {}
                    # Prefer the latest gap verification report and skip duplicate cross-report evidence rows.
                    if rec["evidence_id"].startswith("gapv:") and prov.get("is_latest_for_gap") is False:
                        continue
                    if rec["evidence_id"].startswith("gapev:") and prov.get("is_duplicate_across_reports") is True:
                        continue
                    summary_txt = str(rec.get("content_summary") or "").strip()
                    if not summary_txt or summary_txt.lower() in seen_summaries:
                        continue
                    seen_summaries.add(summary_txt.lower())
                    lines.append(f"- [{rec['origin']}] {summary_txt}.")
                    emitted += 1
                    if emitted >= 6:
                        break
            else:
                lines.append(f"[MISSING: Required project evidence for section '{section['heading']}'.]")

        return "\n\n".join(lines), used_ev_ids

    def generate_section(
        self,
        *,
        manuscript: dict[str, Any],
        section: dict[str, Any],
        evidence_records: list[dict[str, Any]],
        citations: list[dict[str, Any]],
        raw_evidence: dict[str, Any],
        approved_context: list[dict[str, Any]],
        params: SectionGenerateInput,
    ) -> dict[str, Any]:
        sec_type = section["section_type"]
        spec = _SECTION_SPECS.get(sec_type) or {"objective": f"Draft the {section['heading']} section.", "categories": []}
        relevant_cats = set(spec["categories"])
        relevant = [e for e in evidence_records if e["evidence_type"] in relevant_cats]
        fallback_text, ev_ids = self._deterministic_grounded_draft(
            manuscript=manuscript,
            section=section,
            evidence_records=evidence_records,
            citations=citations,
            raw_evidence=raw_evidence,
        )

        if self._llm is None:
            return {
                "content": fallback_text,
                "evidence_references": ev_ids,
                "citation_references": [c["citation_key"] for c in citations] if sec_type in {"related_work", "references", "introduction", "discussion"} else [],
                "generation_metadata": {"mode": "grounded_deterministic", "model": "deterministic", "ai_generated": True},
            }

        ev_block = "\n".join(
            f"- {e['evidence_id']} [{e['origin']}/{e['verification_status']}]: {e['content_summary']}"
            for e in relevant[:15]
        ) or "(No evidence records in this category)"
        cite_block = "\n".join(f"- [{c['citation_key']}] {c.get('formatted_reference')}" for c in citations[:20]) or "(No citations)"
        prev_block = "\n".join(
            f"Section '{s['heading']}': {(s.get('content') or '')[:300]}"
            for s in approved_context
            if s.get("status") == "approved"
        )
        prompt = (
            "You are drafting ONE scientific manuscript section strictly from verified project evidence.\n"
            f"Target venue: {manuscript.get('target_venue') or 'General academic journal'}; "
            f"Manuscript type: {manuscript.get('manuscript_type')}; Style: {params.writing_style}; "
            f"Target length: ~{params.target_word_count} words.\n"
            f"Section: {section['heading']} ({sec_type}). Objective: {params.objective or spec['objective']}\n"
            "STRICT RULES:\n"
            "1. Use ONLY the provided evidence and citations. NEVER invent numbers, metrics, datasets, hardware, papers, or DOIs.\n"
            "2. Do NOT claim novelty unless verified gap reports confirm zero already-solved prior work.\n"
            "3. Do NOT claim experimental success unless verified ModelEvaluation records exist.\n"
            "4. Preserve exact metric precision from evaluation records. Mark missing items as [MISSING: ...].\n\n"
            f"EVIDENCE:\n{ev_block}\n\nCITATIONS:\n{cite_block}\n\nAPPROVED PRIOR CONTEXT:\n{prev_block}\n"
        )
        resp = self._llm.generate(prompt, model=params.model, temperature=0.1)
        text = (resp.text or "").strip() or fallback_text
        return {
            "content": text,
            "evidence_references": ev_ids,
            "citation_references": [c["citation_key"] for c in citations if c["citation_key"] in text],
            "generation_metadata": {
                "mode": "llm_provider",
                "provider": resp.provider,
                "model": resp.model,
                "ai_generated": True,
            },
        }

    def rewrite_section(
        self,
        *,
        manuscript: dict[str, Any],
        section: dict[str, Any],
        citations: list[dict[str, Any]],
        params: SectionRewriteInput,
    ) -> dict[str, Any]:
        original = section.get("content") or ""
        if not original.strip():
            return {
                "suggested_content": "[MISSING: No existing section content to rewrite.]",
                "metadata": {"mode": params.mode, "provider": "none"},
            }
        if self._llm is None:
            text = original.strip()
            if params.mode == "concise":
                sentences = [s.strip() for s in text.split(".") if s.strip()]
                text = ". ".join(sentences[: max(1, len(sentences) // 2)]) + "."
            elif params.mode == "cite" and params.citation_keys:
                cite_tags = " ".join(f"[{k}]" for k in params.citation_keys)
                text = f"{text} {cite_tags}".strip()
            elif params.mode == "summarize":
                lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
                text = lines[0] if lines else text
            else:
                text = f"{text}\n\n[Refinement note ({params.mode}): {params.instructions or 'Clarity and academic tone polish.'}]"
            return {
                "suggested_content": text,
                "metadata": {"mode": params.mode, "provider": "deterministic", "model": "deterministic"},
            }

        prompt = (
            f"Rewrite this manuscript section ({section['heading']}) using mode='{params.mode}'.\n"
            f"Citation keys allowed: {', '.join(params.citation_keys or [c['citation_key'] for c in citations])}.\n"
            f"Additional instructions: {params.instructions or 'Preserve all exact numbers and citations.'}\n"
            "STRICT RULE: Never add fabricated metrics, papers, or unsupported claims.\n\n"
            f"ORIGINAL CONTENT:\n{original}"
        )
        resp = self._llm.generate(prompt, model=params.model, temperature=0.1)
        return {
            "suggested_content": (resp.text or "").strip() or original,
            "metadata": {"mode": params.mode, "provider": resp.provider, "model": resp.model},
        }

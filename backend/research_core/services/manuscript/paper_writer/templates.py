"""Section plan for a research proposal paper written from a verified research gap.

A proposal describes work that has NOT been carried out yet, so no section may report results
of the proposed method. Every number in the text must come from a cited library paper.
"""

from __future__ import annotations

from dataclasses import dataclass

# Approximate body length (abstract and references excluded) per requested paper length.
LENGTH_WORDS: dict[str, int] = {"short": 3500, "full": 6000, "long": 9000}

# How many library papers are read and turned into fact cards per paper length.
MAX_PAPERS: dict[str, int] = {"short": 10, "full": 16, "long": 22}

# Most fact cards handed to one section prompt.
MAX_CARDS_PER_SECTION: dict[str, int] = {"short": 18, "full": 26, "long": 34}

MIN_SECTION_WORDS = 120
MAX_SECTION_WORDS = 1600


@dataclass(frozen=True)
class SectionPlan:
    section_type: str
    heading: str
    share: float  # share of the body word budget
    card_kinds: tuple[str, ...]  # fact-card kinds this section draws on first
    guidance: str


PROPOSAL_SECTIONS: tuple[SectionPlan, ...] = (
    SectionPlan(
        "introduction",
        "1. Introduction",
        0.12,
        ("background", "finding", "limitation"),
        "Open with the broader research context and why the area matters, grounded in cited work. "
        "Narrow down to the specific problem and the research gap. State what this paper proposes. "
        "End with a short bullet list of 3-4 contributions of this proposal (for example: a proposed "
        "method, an evaluation protocol, an analysis plan) and one sentence describing how the rest "
        "of the paper is organised. Contributions are proposals, never achieved results.",
    ),
    SectionPlan(
        "related_work",
        "2. Related Work",
        0.18,
        ("method", "finding", "dataset", "limitation", "background"),
        "Synthesise prior work into 2-4 themes, each under a '### ' sub-heading. Compare approaches, "
        "datasets and reported findings across papers instead of summarising papers one by one. "
        "Cite generously. If a comparison table of prior work is provided, introduce it and discuss the "
        "patterns it reveals instead of repeating its cells. Close by explaining what the existing work "
        "leaves unresolved, which leads to the gap addressed in this paper.",
    ),
    SectionPlan(
        "problem_statement",
        "3. Research Gap and Problem Statement",
        0.10,
        ("limitation", "finding"),
        "Define the research gap precisely using the verified gap record: what is missing, the evidence "
        "that it is missing, and any contradicting evidence or partial solutions. Explain why current "
        "approaches do not close the gap; if a gap-map figure is provided, walk the reader through it. "
        "Finish with a precise problem definition (in bold: **Problem definition.**) and the central "
        "research question.",
    ),
    SectionPlan(
        "research_objectives",
        "4. Research Questions and Hypotheses",
        0.08,
        ("finding", "metric"),
        "List the research questions as RQ1, RQ2, ... (one sentence each) and explain how they follow "
        "from the gap. Then state the testable hypotheses H1, H2, ... in prose, one short paragraph each, "
        "explaining the reasoning behind each prediction and which RQ it answers. If a hypotheses table is "
        "provided, it carries the variables and refutation criteria: refer to it instead of repeating them "
        "as nested lists. If an approved hypothesis is provided, build on it faithfully.",
    ),
    SectionPlan(
        "methodology",
        "5. Proposed Approach",
        0.16,
        ("method", "dataset"),
        "Describe the proposed approach: an overview, its main components and how they interact, and "
        "the reasoning behind each design choice, contrasting it with the cited prior methods. Use "
        "'### ' sub-headings for components. If an architecture figure is provided, describe the approach "
        "following its components and data flow. Define the key quantities (for example the training "
        "objective or a diversity measure) with numbered display equations where that adds precision. "
        "If an approved solution design or methodology is provided, follow it. Write in the future tense: "
        "this approach has not been implemented or tested yet.",
    ),
    SectionPlan(
        "experimental_setup",
        "6. Experimental Design and Evaluation Plan",
        0.13,
        ("dataset", "metric", "method"),
        "Specify how the hypotheses will be tested: candidate datasets (only datasets named in the fact "
        "cards, cited; otherwise describe the data requirements), baselines taken from the cited "
        "literature, evaluation metrics, the experimental protocol (splits, repetitions, controls), "
        "planned ablations and the statistical analysis plan. Define the primary metric with a display "
        "equation if it is not standard. If an evaluation-design table or a work-plan figure is provided, "
        "refer to them and explain the schedule briefly. Future tense throughout.",
    ),
    SectionPlan(
        "expected_outcomes",
        "7. Expected Outcomes and Contributions",
        0.08,
        ("finding",),
        "Describe what the study is expected to show if the hypotheses hold, and what it would mean if "
        "they do not. Explain the expected scientific and practical contributions. Never state numeric "
        "performance expectations as facts; frame every expectation as a hypothesis to be tested.",
    ),
    SectionPlan(
        "limitations",
        "8. Limitations and Threats to Validity",
        0.07,
        ("limitation",),
        "Discuss the limitations of the proposed study, including those recorded in the verified gap "
        "(known limitations and unresolved assumptions). Organise threats to validity as internal, "
        "external and construct validity, and say how each will be mitigated. If a threats table is "
        "provided, refer to it and discuss the most serious threats in prose rather than repeating it.",
    ),
    SectionPlan(
        "ethics_statement",
        "9. Ethical Considerations",
        0.03,
        (),
        "Cover the ethical aspects that apply to this research area: data privacy and consent, bias and "
        "fairness, potential misuse, and environmental cost where relevant. Add a short data-availability "
        "plan. End with this disclosure sentence: 'Parts of this manuscript were drafted with the "
        "assistance of AI writing tools; the authors reviewed and take responsibility for all content.'",
    ),
    SectionPlan(
        "conclusion",
        "10. Conclusion and Future Work",
        0.05,
        ("finding",),
        "Summarise the gap, the proposed approach and the evaluation plan in a few sentences, without "
        "repeating earlier wording. Close with concrete directions for future work beyond this proposal.",
    ),
)

PLAN_BY_TYPE: dict[str, SectionPlan] = {plan.section_type: plan for plan in PROPOSAL_SECTIONS}

PROPOSAL_OUTLINE: tuple[tuple[str, str], ...] = (
    ("abstract", "Abstract"),
    *((plan.section_type, plan.heading) for plan in PROPOSAL_SECTIONS),
    ("references", "References"),
)


def section_word_target(section_type: str, length: str) -> int:
    plan = PLAN_BY_TYPE.get(section_type)
    total = LENGTH_WORDS.get(length, LENGTH_WORDS["full"])
    if plan is None:
        return 400
    return max(MIN_SECTION_WORDS, min(MAX_SECTION_WORDS, round(total * plan.share / 10) * 10))

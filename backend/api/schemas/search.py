from pydantic import BaseModel, Field


class DocumentSummaryRequest(BaseModel):
    query: str = Field(..., min_length=1)
    document_id: str = Field(..., min_length=1)
    entry_id: str | None = Field(
        default=None,
        description=(
            "Saved research-session entry (from SearchResponse.entry_id). "
            "When given with an X-Client-Id header, the summary is also "
            "stored in that entry so the session reopens with it."
        ),
    )


class AnswerRequest(BaseModel):
    entry_id: str = Field(
        ...,
        min_length=1,
        description="Saved question (SearchResponse.entry_id) to answer from its papers.",
    )


class SearchRequest(BaseModel):
    query: str = Field(
        min_length=1,
        max_length=1000,
        description=(
            "Research topic or question, or a follow-up in plain words. "
            "Within a session it is read in the light of the earlier questions."
        ),
    )
    limit: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Maximum number of matching documents to return.",
    )
    include_summaries: bool = Field(
        default=True,
        description=(
            "When false, return retrieval results promptly without LLM "
            "summarization (summaries can be fetched per document via "
            "POST /api/search/summary/). Defaults to true so existing "
            "clients keep the previous full-response behaviour."
        ),
    )
    literal: bool = Field(
        default=False,
        description="Search exactly the words given, without interpreting them.",
    )
    session_id: str | None = Field(
        default=None,
        description=(
            "Continue this saved research session (from a previous "
            "SearchResponse.session_id) instead of starting a new one. "
            "Requires the X-Client-Id header of the session's owner."
        ),
    )


class PassageBlock(BaseModel):
    """A display-oriented passage block linked to original PDF offsets."""

    type: str = Field(
        description="Block type: heading, paragraph, list_item, or metadata."
    )
    text: str
    source_start: int | None = None
    source_end: int | None = None


class RelevantPassage(BaseModel):
    """A passage extracted from the original PDF page text."""

    chunk_id: str
    chunk_index: int
    section_chunk_index: int | None = None
    section_title: str | None = None
    parent_section_title: str | None = None

    page_start: int | None = None
    page_end: int | None = None
    page_number: int | None = None

    source_start: int | None = None
    source_end: int | None = None
    source_precision: str | None = None
    source_spans: list[dict] = Field(default_factory=list)

    blocks: list[PassageBlock] = Field(default_factory=list)

    similarity_score: float | None = None
    hybrid_score: float | None = None
    relevance_score: float | None = None

    hybrid_rank: int | None = None
    semantic_rank: int | None = None
    lexical_rank: int | None = None

    # Cross-encoder reranking metadata
    reranker_score: float | None = None
    reranker_rank: int | None = None
    ranking_stage: str | None = None

    # Optional for compact responses; blocks are the primary display content.
    content: str | None = None


class RelevantTable(BaseModel):
    """A relevant structured table with retrieval and reranking metadata."""

    table_id: str
    document_id: str

    title: str | None = None
    source_name: str | None = None
    source_url: str | None = None
    pdf_url: str | None = None

    table_index: int
    table_number: int | None = None
    table_title: str | None = None
    section_title: str | None = None
    parent_section_title: str | None = None
    page_start: int
    page_end: int

    column_headers: list | None = None
    table_data: list
    raw_table_data: list | None = None
    table_text: str | None = None
    footnotes: list | None = None

    page_fragments: list | None = None
    coordinates: list | dict | None = None

    # How column_headers was obtained for display: "extracted", "first_row"
    # (recognised header row(s) of table_data) or "none" (no header shown).
    header_source: str | None = None
    # Per display column: True when most cells are numbers (right-aligned).
    numeric_columns: list[bool] | None = None

    similarity_score: float | None = None

    # Cross-encoder table reranking metadata
    table_reranker_score: float | None = None
    table_reranker_rank: int | None = None
    ranking_stage: str | None = None


class RelevantFigure(BaseModel):
    """A figure (chart, diagram, image) matched to the query or cited by a
    displayed passage."""

    figure_id: str
    document_id: str
    content_type: str = "figure"

    figure_index: int
    figure_number: int | None = None
    page_number: int
    figure_type: str = "other"

    caption: str | None = None
    referenced_by: list[str] = Field(default_factory=list)
    description: str | None = None

    # Approximate values read from a chart; see values_are_estimates.
    data_json: dict | None = None
    latex: str | None = None
    values_are_estimates: bool = False

    method: str | None = None
    confidence: float | None = None

    # Relative to the API base URL.
    image_url: str
    image_width: int | None = None
    image_height: int | None = None

    # "retrieval" (matched the query) or "cited_in_passage".
    matched_by: str | None = None
    similarity_score: float | None = None
    figure_reranker_score: float | None = None


class SearchSummaryCitation(BaseModel):
    """One piece of evidence backing a summary claim."""

    citation_number: int | None = None
    document_id: str | None = None
    chunk_id: str | None = None
    table_id: str | None = None
    section_title: str | None = None
    page_number: int | None = None
    quote_snippet: str | None = None
    # Optional self-contained traceability so the UI can render a source panel
    # without always joining citations back to `results`/`relevant_tables`.
    document_title: str | None = None
    source_name: str | None = None
    pdf_url: str | None = None
    source_url: str | None = None


class QueryAlignment(BaseModel):
    """Assessment of how directly a document matches the user's query."""

    relevance_level: str = Field(
        default="partial",
        description="direct | partial | tangential",
    )
    scope_note: str | None = None


class StudyProfile(BaseModel):
    """Compact structured metadata extracted from a paper."""

    methodology: str | None = None
    sample_or_dataset: str | None = None
    region_and_timeframe: str | None = None


class BriefFact(BaseModel):
    label: str
    value: str


class BriefFinding(BaseModel):
    text: str
    page: int | None = None


class BriefSection(BaseModel):
    section: str
    summary: str


class SummaryBrief(BaseModel):
    """Structured per-paper brief (search/research_brief.py)."""

    version: int = 1
    overview: str | None = None
    tldr: str | None = None  # version 1 briefs
    relevance: str | None = None
    objective: str | None = None
    facts: list[BriefFact] = Field(default_factory=list)
    contents: list[BriefSection] = Field(default_factory=list)
    key_findings: list[BriefFinding] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    data_highlights: list[BriefFinding] = Field(default_factory=list)
    conclusion: str | None = None
    limitations: list[str] = Field(default_factory=list)
    future_work: list[str] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)


class SearchSummary(BaseModel):
    """Query-aligned, evidence-grounded summary of search results."""

    status: str = Field(
        description="generated | extractive | no_results | unavailable"
    )
    model_used: str | None = None
    query_alignment: QueryAlignment | None = None
    study_profile: StudyProfile | None = None
    executive_synthesis: str | None = None
    key_findings_methods_quantitative_highlights: str | None = None
    research_gaps_limitations: str | None = None
    actionable_research_directions: str | None = None
    citations: list[SearchSummaryCitation] = Field(default_factory=list)
    brief: SummaryBrief | None = None
    message: str | None = None


class ResearchPaperResult(BaseModel):
    """A paper result with document-level and passage-level ranking metadata."""

    document_id: str
    # The paper's number in the answer it was first shown in, when a follow-up
    # shows earlier papers again ("compare #1 and #3"); cards and citations use it.
    card_number: int | None = None
    title: str | None = None
    abstract: str | None = None
    authors: list[str] = Field(default_factory=list)
    published_date: str | None = None
    source_name: str | None = None
    source_url: str | None = None
    pdf_url: str | None = None

    # Aggregated cross-encoder score across the strongest passages.
    document_relevance_score: float | None = None
    document_header_reranker_score: float | None = None

    # Deliberately excludes server-local file_path.
    similarity_score: float | None = None
    hybrid_score: float | None = None
    relevance_score: float | None = None

    hybrid_rank: int | None = None
    semantic_rank: int | None = None
    lexical_rank: int | None = None

    # Cross-encoder reranking metadata for the strongest passage.
    reranker_score: float | None = None
    reranker_rank: int | None = None
    ranking_stage: str | None = None

    retrieved_chunk_count: int
    relevant_passages: list[RelevantPassage]

    # Kept as an empty compatibility field; tables are returned at the response root.
    relevant_tables: list[RelevantTable] = Field(default_factory=list)

    # Figures for this paper (at most FIGURES_PER_DOCUMENT).
    relevant_figures: list[RelevantFigure] = Field(default_factory=list)

    # Per-document query-aligned summary grounded in full stored content.
    summary: SearchSummary | None = None


class SearchResponse(BaseModel):
    query: str
    total_results: int
    results: list[ResearchPaperResult]
    total_tables: int
    relevant_tables: list[RelevantTable]
    total_figures: int = 0
    summary: SearchSummary | None = None
    # Set when the search was saved to the caller's Recents (X-Client-Id sent).
    session_id: str | None = None
    entry_id: str | None = None
    # Questions now in the session, including this one.
    entry_count: int | None = None
    # How the message was understood: what was searched and with which filters.
    interpretation: "SearchInterpretation | None" = None
    # A short reply instead of a search (greetings, help, unclear messages).
    reply: str | None = None


class SearchFilters(BaseModel):
    year_from: int | None = None
    year_to: int | None = None
    sources: list[str] | None = None


class SearchInterpretation(BaseModel):
    kind: str = Field(
        description="search; papers (a question about papers already shown, no new search); or chat (a reply)."
    )
    query: str = Field(
        description="What was searched for, or for papers the question looked for inside them (standalone)."
    )
    original: str = Field(description="The message as typed.")
    method: str = Field(description="literal, rules, model or fallback.")
    rewritten: bool = False
    follow_up: bool = False
    filters: SearchFilters = Field(default_factory=SearchFilters)
    # kind "papers": the card numbers asked about (empty: all shown) and the question they came from.
    papers: list[int] = Field(default_factory=list)
    based_on_entry_id: str | None = None


SearchResponse.model_rebuild()

from pydantic import BaseModel, Field


class DiscoveryRequest(BaseModel):
    query: str = Field(
        min_length=3,
        max_length=1000,
        description="Research topic to discover papers across academic sources.",
    )

    max_results_per_source: int = Field(
        default=10,
        ge=1,
        le=25,
        description=(
            "Maximum papers to retrieve from each source. Defaults to 10 "
            "per source so the merged, deduplicated candidate pool can "
            "yield roughly 20-25 relevant results when sources have "
            "enough matches."
        ),
    )

    exact: bool = Field(
        default=False,
        description=(
            "Search the topic exactly as typed. By default misspelled words "
            "are corrected first (see corrected_from in the response)."
        ),
    )


class DiscoveryPaper(BaseModel):
    title: str | None = None
    abstract: str | None = None
    authors: list[str] = Field(default_factory=list)
    published_date: str | None = None
    doi: str | None = None
    source_url: str | None = None
    pdf_url: str | None = None
    sources: list[str] = Field(default_factory=list)
    external_id: str | None = None


class DiscoveryResponse(BaseModel):
    query: str = Field(description="The topic that was searched (spelling corrected unless exact).")
    corrected_from: str | None = Field(
        default=None,
        description="The topic as typed, when its spelling was corrected before searching.",
    )
    missing_terms: list[str] = Field(
        default_factory=list,
        description=(
            "Topic words that none of the papers found mention: the results "
            "then only match the rest of the topic."
        ),
    )
    total_results: int
    results: list[DiscoveryPaper]
    source_errors: dict[str, str] = Field(default_factory=dict)
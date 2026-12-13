# TopicDoc Finder MCP server

The server is an independent stdio MCP process. From `backend/`, install the
official MCP Python SDK if it is not already available:

```powershell
python -m pip install mcp
```

Gemini is the default provider and uses the existing Google GenAI SDK:

```powershell
$env:GEMINI_API_KEY = "..."
python -m mcp_server
```

Optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `RESEARCH_CORE_PROVIDER` | `gemini` | Provider selection; Gemini is currently implemented |
| `GEMINI_API_KEY` | unset | Gemini credential (required for live generation) |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Primary model |
| `GEMINI_FALLBACK_MODEL` | empty | Optional fallback model |
| `GEMINI_MAX_RETRIES` | `3` | Attempts per model for retryable errors |
| `GEMINI_MIN_REQUEST_INTERVAL` | `13` | Minimum seconds between requests |
| `RESEARCH_UPLOAD_DIRECTORY` | System temporary directory under `topicdoc_finder_uploads` | Temporary safe-copy directory |
| `RESEARCH_MAX_PDF_BYTES` | `52428800` | Maximum PDF size |
| `RESEARCH_REPOSITORY_BACKEND` | `json` | `json`, `postgres`, or `none` |
| `RESEARCH_JSON_STORAGE_DIR` | Per-user application data directory | Directory containing the JSON records and lock file |
| `DATABASE_URL` | unset | PostgreSQL connection used when the repository backend is `postgres` |

Example Claude Desktop configuration (replace paths and Python executable):

```json
{
  "mcpServers": {
    "topicdoc-finder": {
      "command": "C:\\path\\to\\python.exe",
      "args": ["-m", "mcp_server"],
      "cwd": "C:\\path\\to\\topicdoc-finder\\backend",
      "env": {
        "GEMINI_API_KEY": "YOUR_KEY"
      }
    }
  }
}
```

Tools: `analyze_paper`, `get_paper_analysis`, `list_paper_analyses`,
`discover_research_gaps`, `discover_gaps_for_saved_paper`,
`analyze_and_discover_gaps`, `get_research_gap_report`,
`compare_research_papers`, and `get_comparison_report`.
`get_document_information` is not registered because no document metadata
repository adapter exists.

Resources: `research://documentation`, `research://dimensions`,
`research://workflow`, `research://schemas`, and
`research://configuration`. Prompts: `analyze_research_paper`,
`discover_research_gaps_prompt`, and `compare_research_papers_prompt`.

The default repository stores records in `research_records.json` under the
user's application-data directory (Windows: `%LOCALAPPDATA%\TopicDocFinder\ResearchMCP`;
Linux/macOS: `$XDG_DATA_HOME/topicdoc-finder/research-mcp`, falling back to
`~/.local/share/topicdoc-finder/research-mcp`). Set
`RESEARCH_JSON_STORAGE_DIR` to choose another directory. The JSON file contains
paper analyses, gap reports, comparisons, ISO 8601 UTC timestamps, source
metadata, and relationship IDs. A lock file and atomic replacement protect
concurrent updates. The adapter stores analysis results only, not provider
configuration or credentials. The file has a top-level `schema_version` and a
`records` object keyed by UUID; each value contains `record_type`, timestamps,
source metadata, source analysis IDs, and the validated result under `data`.

To inspect records, open `research_records.json` in the configured directory,
or call `list_paper_analyses` for paginated metadata. Set
`RESEARCH_REPOSITORY_BACKEND=none` to disable persistence or `postgres` to use
the existing `analysis_reports` table. A host may inject a
different `AnalysisRepository` implementation. IDs returned by repository
save methods are the canonical IDs returned by MCP tools and accepted by the
corresponding retrieval tools.

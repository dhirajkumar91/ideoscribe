"""Short, model-written titles for the Recents list.

Uses the same providers and key pools as search summarization
(Groq, then Gemini, then OpenAI). If none is available or all fail, the
session keeps its fallback title (the query itself), so this never fails
a request.
"""

import re

import chat_backup
from usage_tracking import track_step

MAX_TITLE_CHARS = 80
MAX_CONTEXT_TITLES = 5


def fallback_title(query):
    """Title used until (or instead of) a generated one: the cleaned query."""
    text = re.sub(r"\s+", " ", str(query or "")).strip()
    if not text:
        return "Untitled research"
    text = text[0].upper() + text[1:]
    if len(text) <= MAX_TITLE_CHARS:
        return text
    return text[:MAX_TITLE_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def _build_prompt(query, paper_titles):
    papers = "\n".join(f"- {title}" for title in paper_titles[:MAX_CONTEXT_TITLES]) or "- (no matching papers)"
    return (
        "Write a short title for a research session, like a chat title in an AI assistant.\n"
        "Rules: 2 to 6 words, Title Case, no quotes, no trailing punctuation, "
        "describe the research topic (not the act of searching), "
        "do not invent facts beyond the question.\n\n"
        f"User question: {query}\n"
        f"Top matching papers:\n{papers}\n\n"
        'Return only JSON: {"title": "..."}'
    )


def _clean_title(value):
    if not isinstance(value, str):
        return None
    title = re.sub(r"\s+", " ", value).strip().strip("\"'“”‘’`").rstrip(".!?:;,")
    if not title or len(title) > MAX_TITLE_CHARS:
        return None
    return title


def generate_session_title(query, paper_titles=()):
    """Return a model-written title, or None when no provider produced one."""
    with track_step("session_title"):
        return _generate_title(query, paper_titles)


def _generate_title(query, paper_titles):
    # Imported lazily: the summarizer module loads provider clients and keys.
    from summarization import summarizer

    prompt = _build_prompt(query, [t for t in paper_titles if t])

    if summarizer.GROQ_API_KEY and summarizer.GROQ_KEY_POOL:
        try:
            parsed, _model = summarizer._generate_with_groq(prompt)
            title = _clean_title(parsed.get("title"))
            if title:
                return title
        except Exception as error:  # noqa: BLE001 - titles are best-effort
            print(f"[SESSION TITLE] Groq failed: {type(error).__name__}")

    if summarizer.GEMINI_KEY_POOL and summarizer.API_KEY is not None:
        try:
            client = summarizer._create_client()
            if client is not None:
                response, _model = summarizer._generate_with_model_fallback(
                    client=client,
                    contents=[prompt],
                    description="Research session title",
                )
                title = _clean_title(summarizer.parse_json_response(response.text).get("title"))
                if title:
                    return title
        except Exception as error:  # noqa: BLE001 - titles are best-effort
            print(f"[SESSION TITLE] Gemini failed: {type(error).__name__}")

    if chat_backup.OPENAI.is_available():
        try:
            answer = chat_backup.OPENAI.generate(
                prompt, step="session_title", json_output=True,
                max_tokens=200, reasoning_effort="none",
            )
            title = _clean_title(summarizer.parse_json_response(answer.text).get("title"))
            if title:
                return title
        except Exception as error:  # noqa: BLE001 - titles are best-effort
            print(f"[SESSION TITLE] OpenAI failed: {type(error).__name__}")

    return None

"""Time the research chat end to end against a running server (local or AppSail).

Plays a short conversation the way the browser does: each question is
searched (POST /api/search/), then its written answer is streamed
(POST /api/search/answer/). Reports how long each step takes against the
hosting limit: AppSail ends a request after about 40 seconds.

    python scripts/chat_latency.py --base-url https://<your-app>.catalystappsail.in
    python scripts/chat_latency.py                      # http://127.0.0.1:8000
    python scripts/chat_latency.py -q "graph neural networks" -q "compare #1 and #2"
    python scripts/chat_latency.py --no-answers         # searches only (no AI answer cost)

Sign-in: written answers and follow-ups need a signed-in user. Put the token
in the environment variable IDEOSCRIBE_TOKEN (in the browser it is the
localStorage item "ideoscribe-auth-token"). Without it only guest searches
are timed. A signed-in run is saved as a new chat in that user's Recents and
uses their daily AI allowance.
"""

import argparse
import json
import os
import sys
import time

import httpx

REQUEST_LIMIT_SECONDS = 40.0   # AppSail ends a request after about this long
WARN_SECONDS = 30.0            # close enough to the limit to look at
DEFAULT_QUESTIONS = [
    "machine learning for speech disorders",
    "only papers after 2020",
    "compare #1 and #2",
    "explain your answer more simply",
]


def _verdict(seconds):
    if seconds >= REQUEST_LIMIT_SECONDS:
        return "OVER LIMIT"
    if seconds >= WARN_SECONDS:
        return "near limit"
    return ""


def _time_health(client):
    started = time.perf_counter()
    try:
        client.get("/health", timeout=90).raise_for_status()
    except httpx.HTTPError as exc:
        return None, f"{type(exc).__name__}: {exc}"
    return time.perf_counter() - started, ""


def _search(client, question, session_id):
    body = {"query": question, "include_summaries": False}
    if session_id:
        body["session_id"] = session_id
    started = time.perf_counter()
    response = client.post("/api/search/", json=body, timeout=120)
    seconds = time.perf_counter() - started
    if response.status_code != 200:
        raise RuntimeError(f"search failed ({response.status_code}): {response.text[:200]}")
    return response.json(), seconds


def _answer(client, entry_id):
    """(seconds to the first word, total seconds, outcome)."""
    started = time.perf_counter()
    first = None
    outcome = "no answer"
    with client.stream("POST", "/api/search/answer/", json={"entry_id": entry_id}, timeout=120) as response:
        if response.status_code != 200:
            response.read()
            return None, time.perf_counter() - started, f"HTTP {response.status_code}: {response.text[:120]}"
        event = None
        for line in response.iter_lines():
            if line.startswith("event:"):
                event = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and event:
                if event == "token" and first is None:
                    first = time.perf_counter() - started
                elif event == "done":
                    answer = json.loads(line.split(":", 1)[1]).get("answer") or {}
                    outcome = f"done, {len(answer.get('citations') or [])} cited"
                elif event == "error":
                    outcome = "error: " + str(json.loads(line.split(":", 1)[1]).get("message"))[:100]
    return first, time.perf_counter() - started, outcome


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("-q", "--question", action="append", help="a question to ask (repeatable; in order)")
    parser.add_argument("--no-answers", action="store_true", help="time the searches only")
    args = parser.parse_args(argv)

    token = os.environ.get("IDEOSCRIBE_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    questions = args.question or DEFAULT_QUESTIONS
    worst = 0.0

    with httpx.Client(base_url=args.base_url.rstrip("/"), headers=headers) as client:
        seconds, problem = _time_health(client)
        if seconds is None:
            print(f"Server not reachable at {args.base_url}: {problem}")
            return 2
        print(f"Health check: {seconds:.1f}s" + ("  (a cold start after idle shutdown shows here)" if seconds > 5 else ""))
        if not token:
            print("No IDEOSCRIBE_TOKEN: timing guest searches only (no follow-ups, no written answers).")
        print()
        print(f"{'question':<40} {'search':>7} {'1st word':>9} {'answer':>7}  notes")

        session_id = None
        for question in questions:
            try:
                payload, search_seconds = _search(client, question, session_id)
            except (RuntimeError, httpx.HTTPError) as exc:
                print(f"{question[:40]:<40}  {exc}")
                return 1
            worst = max(worst, search_seconds)
            session_id = payload.get("session_id") or session_id
            kind = (payload.get("interpretation") or {}).get("kind") or "search"
            notes = [kind, f"{len(payload.get('results') or [])} papers"]
            first = total = None
            if payload.get("reply"):
                notes = ["reply"]
            elif token and not args.no_answers and payload.get("entry_id") and payload.get("results"):
                first, total, outcome = _answer(client, payload["entry_id"])
                worst = max(worst, total)
                notes.append(outcome)
                if _verdict(total):
                    notes.append(f"answer {_verdict(total)}")
            if _verdict(search_seconds):
                notes.append(f"search {_verdict(search_seconds)}")
            print(f"{question[:40]:<40} {search_seconds:6.1f}s "
                  f"{(f'{first:.1f}s' if first is not None else '-'):>9} "
                  f"{(f'{total:.1f}s' if total is not None else '-'):>7}  {', '.join(notes)}")
            if not token:
                session_id = None  # guests have no saved chat to follow up in

    print()
    print(f"Slowest request: {worst:.1f}s (limit about {REQUEST_LIMIT_SECONDS:.0f}s)")
    return 1 if worst >= REQUEST_LIMIT_SECONDS else 0


if __name__ == "__main__":
    sys.exit(main())

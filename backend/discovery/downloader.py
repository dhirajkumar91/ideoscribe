import hashlib
import os
import re
import tempfile
import threading
import time
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import file_storage
import requests
from requests.adapters import HTTPAdapter
from urllib3.exceptions import HTTPError as Urllib3HTTPError
from urllib3.util.retry import Retry

from database.document_repository import (
    DOWNLOADS_DIR,
    find_existing_document,
    save_document_metadata,
)


# Unfinished downloads (.part files) are written here; finished PDFs are handed
# to file_storage, which keeps them here too or uploads them to R2.
DOWNLOAD_DIR = DOWNLOADS_DIR
try:
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    # A read-only app folder (AppSail): with STORAGE_MODE=r2 nothing is kept
    # there, and unfinished downloads go to the temporary folder instead.
    pass

# (connect, read) timeouts: an unreachable host fails fast, while a slow
# but live server still gets a full minute between bytes.
PDF_TIMEOUT = (15, 60)
OPENALEX_TIMEOUT = (10, 20)

# Stall detection. Slow servers (arXiv often serves ~10-20 KB/s per
# connection) must be allowed to finish, so a download is only abandoned
# when it has effectively stopped: less than STALL_MIN_BYTES arriving in
# a STALL_WINDOW_SECONDS window. A connection that sends nothing at all is
# cut by the socket read timeout in PDF_TIMEOUT.
STALL_WINDOW_SECONDS = 60
STALL_MIN_BYTES = 16 * 1024

# Absolute backstop for one PDF transfer, however it is progressing.
MAX_DOWNLOAD_SECONDS = 30 * 60

PROGRESS_LOG_SECONDS = 30

CHUNK_SIZE = 64 * 1024

_thread_local = threading.local()


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/pdf,*/*",
}


def _http_session():
    """
    One pooled requests session per worker thread (sessions are not
    thread-safe). Reusing it keeps TCP/TLS connections alive between the
    original URL, OpenAlex and alternative URLs, and transient failures
    (connection resets, 429/5xx) are retried briefly instead of failing
    the paper outright.
    """

    session = getattr(_thread_local, "session", None)

    if session is None:
        retry = Retry(
            total=2,
            connect=2,
            read=0,
            status=2,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=False,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_maxsize=10)
        session = requests.Session()
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        _thread_local.session = session

    return session


def _clean_filename_part(value):
    """Remove characters that are invalid in Windows/Unix file names."""

    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(value))
    return re.sub(r"\s+", "_", value.strip())


def create_filename(paper):
    """Create a safe filename for a research paper."""

    title = paper.get("title") or "research_paper"
    external_id = paper.get("external_id") or paper.get("doi") or ""

    # Windows rejects names ending in a dot or space.
    title = _clean_filename_part(title)[:100].rstrip(". ") or "research_paper"
    external_id = _clean_filename_part(external_id)[-40:]

    if external_id:
        filename = f"{title}_{external_id}.pdf"
    else:
        filename = f"{title}.pdf"

    return filename


def infer_source_name(paper, successful_pdf_url=None):
    """Return a meaningful source name from metadata or URLs."""

    source_name = paper.get("source_name")
    if source_name and str(source_name).strip().lower() != "unknown":
        return str(source_name).strip()

    sources = paper.get("sources")
    if isinstance(sources, list) and sources:
        first_source = sources[0]
        if first_source and str(first_source).strip():
            return str(first_source).strip()

    source = paper.get("source")
    if source and str(source).strip().lower() != "unknown":
        return str(source).strip()

    # Prefer the original source URL when present; otherwise use the URL
    # from which the PDF was actually retrieved.
    for url in (paper.get("source_url"), successful_pdf_url, paper.get("pdf_url")):
        if not url:
            continue
        hostname = urlparse(str(url)).hostname
        if hostname:
            hostname = hostname.lower()
            if hostname.startswith("www."):
                hostname = hostname[4:]

            # Normalize common academic hosts to recognizable names.
            known_sources = {
                "arxiv.org": "arXiv",
                "openalex.org": "OpenAlex",
                "semanticscholar.org": "Semantic Scholar",
                "core.ac.uk": "CORE",
                "doi.org": "DOI",
                "pubmed.ncbi.nlm.nih.gov": "PubMed",
                "ncbi.nlm.nih.gov": "PubMed/NCBI",
                "researchgate.net": "ResearchGate",
                "ieee.org": "IEEE",
                "acm.org": "ACM",
                "springer.com": "Springer",
                "springerlink.com": "Springer",
                "sciencedirect.com": "ScienceDirect",
                "nature.com": "Nature",
                "wiley.com": "Wiley",
                "mdpi.com": "MDPI",
                "frontiersin.org": "Frontiers",
                "tandfonline.com": "Taylor & Francis",
                "sagepub.com": "SAGE",
                "jstor.org": "JSTOR",
            }

            for domain, label in known_sources.items():
                if hostname == domain or hostname.endswith("." + domain):
                    return label

            return hostname

    return "unknown"


def find_alternative_pdf_urls(paper):
    """Discover alternative Open Access PDF URLs using paper metadata.

    OpenAlex is used as a metadata discovery service.
    Actual downloading is source-independent.
    """

    doi = paper.get("doi")
    title = paper.get("title")

    headers = {
        "User-Agent": "Ideoscribe/1.0",
    }

    session = _http_session()

    try:
        work = None

        # Attempt DOI-based lookup
        if doi:
            doi = str(doi).strip()
            doi = doi.replace("https://doi.org/", "")
            doi = doi.replace("http://doi.org/", "")
            doi = doi.replace("https://dx.doi.org/", "")

            response = session.get(
                "https://api.openalex.org/works/"
                f"https://doi.org/{doi}",
                headers=headers,
                timeout=OPENALEX_TIMEOUT,
            )

            if response.status_code == 200:
                work = response.json()

        # Fallback to title-based lookup
        if not work and title:
            response = session.get(
                "https://api.openalex.org/works",
                params={
                    "search": title,
                    "per-page": 5,
                },
                headers=headers,
                timeout=OPENALEX_TIMEOUT,
            )

            response.raise_for_status()
            results = response.json().get("results", [])

            if results:
                work = results[0]

        if not work:
            return []

        pdf_urls = []

        # Prioritize the best OA location
        best_location = work.get("best_oa_location") or {}
        best_pdf_url = best_location.get("pdf_url")

        if best_pdf_url:
            pdf_urls.append(best_pdf_url)

        # Collect other OA locations
        for location in work.get("locations") or []:
            pdf_url = (location or {}).get("pdf_url")
            if pdf_url and pdf_url not in pdf_urls:
                pdf_urls.append(pdf_url)

        return pdf_urls

    except (requests.RequestException, ValueError) as error:
        # ValueError: OpenAlex answered with a body that is not JSON.
        print(f"Alternative URL discovery failed: {error}")
        return []


class SaveFailed(Exception):
    """The PDF arrived but could not be written on this server."""


# Why the last download in this thread failed, in plain words (shown to the
# admin in the discovery page's per-paper details).
_last_failure = threading.local()


def _set_failure(reason):
    _last_failure.reason = reason


def last_failure_reason():
    return getattr(_last_failure, "reason", None)


def _host(url):
    return urlparse(str(url or "")).hostname or "the site"


def _request_failure(url, exc, response):
    host = _host(getattr(response, "url", None) or url)
    if response is not None and response.status_code >= 400:
        return f"{host} answered HTTP {response.status_code}"
    if isinstance(exc, requests.Timeout) or "timed out" in str(exc).lower():
        return f"{host} did not respond in time"
    if isinstance(exc, requests.ConnectionError):
        return f"could not connect to {host}"
    return f"{host}: {type(exc).__name__}"


class DownloadStalled(Exception):
    """The server stopped sending data at a usable rate."""


def _iter_body(response):
    """
    Yield the decoded response body as data arrives, enforcing the stall
    rules above.

    Uses read1(), which returns after a single socket read, so the checks
    run every time any data arrives. (iter_content() only returns once a
    whole chunk has been collected, so a server trickling a few bytes at a
    time could block it far past every limit.)
    """

    started = time.monotonic()
    window_started = started
    window_bytes = 0
    total_bytes = 0
    last_log = started

    while True:
        chunk = response.raw.read1(CHUNK_SIZE, decode_content=True)

        if not chunk:
            return

        now = time.monotonic()
        total_bytes += len(chunk)
        window_bytes += len(chunk)

        yield chunk

        if now - started > MAX_DOWNLOAD_SECONDS:
            raise DownloadStalled(
                f"Download exceeded {MAX_DOWNLOAD_SECONDS // 60} minutes."
            )

        if now - window_started >= STALL_WINDOW_SECONDS:
            if window_bytes < STALL_MIN_BYTES:
                raise DownloadStalled(
                    f"Download stalled: {window_bytes} bytes in the last "
                    f"{int(now - window_started)} seconds."
                )
            window_started = now
            window_bytes = 0

        if now - last_log >= PROGRESS_LOG_SECONDS:
            last_log = now
            speed = total_bytes / max(now - started, 1e-6) / 1024
            print(
                f"Downloading {response.url}: "
                f"{total_bytes / 1024 / 1024:.1f} MB at {speed:.0f} KB/s"
            )


def download_pdf_to_temp(url, temporary_path):
    """
    Stream a PDF to temporary_path.

    Returns the file's SHA-256 hex digest when a valid PDF was saved
    (computed while streaming, so registration need not re-read the file),
    or None when the URL failed or did not return a PDF.
    """

    response = None
    _set_failure(None)

    try:
        response = _http_session().get(
            url,
            headers=HEADERS,
            timeout=PDF_TIMEOUT,
            stream=True,
            allow_redirects=True,
        )

        print(f"\nPDF URL: {url}")
        print(f"HTTP Status: {response.status_code}")
        print(f"Content-Type: {response.headers.get('Content-Type')}")
        print(f"Final URL: {response.url}")

        response.raise_for_status()

        iterator = _iter_body(response)

        # Collect at least 1024 bytes before validating: the first network
        # chunk can be shorter than that, which would split or hide the
        # "%PDF-" header and reject a valid PDF.
        head = b""

        for chunk in iterator:
            if chunk:
                head += chunk
                if len(head) >= 1024:
                    break

        if not head:
            print("Rejected: Empty response.")
            _set_failure(f"{_host(response.url)} sent an empty response")
            return None

        # PDF headers may occur within the first 1024 bytes.
        header_position = head[:1024].find(b"%PDF-")

        if header_position == -1:
            print("Rejected: Response is not a valid PDF.")
            print(f"Response preview: {head[:300]!r}")
            content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip()
            _set_failure(f"{_host(response.url)} sent a web page, not a PDF"
                         + (f" ({content_type})" if content_type and "html" not in content_type else ""))
            return None

        sha256 = hashlib.sha256(head)

        try:
            file = open(temporary_path, "wb")
        except OSError as exc:
            raise SaveFailed(exc) from exc

        with file:
            try:
                file.write(head)
            except OSError as exc:
                raise SaveFailed(exc) from exc

            for chunk in iterator:
                try:
                    file.write(chunk)
                except OSError as exc:
                    raise SaveFailed(exc) from exc
                sha256.update(chunk)

        print(f"PDF downloaded successfully: {temporary_path}")
        return sha256.hexdigest()

    except SaveFailed as exc:
        # Not the paper's fault: every other URL would fail the same way.
        error = exc.__cause__ or exc
        print(f"PDF file writing failed: {error}")
        _set_failure(f"could not save the file on the server: {getattr(error, 'strerror', None) or error}")
        raise

    except DownloadStalled as exc:
        print(f"Rejected: {exc}")
        _set_failure(f"{_host(url)}: the download stalled")
        return None

    except (requests.RequestException, Urllib3HTTPError) as exc:
        # urllib3 errors come from reading the body directly (read1).
        print(f"PDF request failed: {type(exc).__name__}: {exc}")
        _set_failure(_request_failure(url, exc, response))

        if response is not None:
            print(f"HTTP Status: {response.status_code}")
            print(f"Final URL: {response.url}")

        return None

    except OSError as exc:
        # Reading the body failed (the network), not writing: writes raise SaveFailed.
        print(f"PDF request failed: {type(exc).__name__}: {exc}")
        _set_failure(_request_failure(url, exc, response))
        return None

    finally:
        if response is not None:
            response.close()


def temporary_folder():
    """Where unfinished downloads are written.

    Local storage: next to the library PDFs, so the finished file is moved
    into place on the same disk. R2: the system temporary folder (or
    DOWNLOAD_TEMP_DIR), because the PDF is uploaded and the copy deleted, and
    the app folder may be read-only (AppSail).
    """

    if not file_storage.is_remote():
        return DOWNLOAD_DIR
    folder = Path(os.getenv("DOWNLOAD_TEMP_DIR") or tempfile.gettempdir()) / "ideoscribe-downloads"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def temporary_path_for(file_path):
    """A temporary path unique to this download (see temporary_folder)."""

    return temporary_folder() / f"{file_path.stem}.{uuid.uuid4().hex[:12]}.part"


def download_and_register_paper(paper):
    """Download a paper PDF and register its metadata.

    Workflow:
    1. Attempt the original PDF URL.
    2. If unsuccessful, discover alternative OA URLs.
    3. Try alternative URLs sequentially.
    4. Validate the PDF.
    5. Register the document in PostgreSQL.

    Returns a dictionary containing the download status.
    """

    original_pdf_url = paper.get("pdf_url")

    if isinstance(original_pdf_url, str):
        original_pdf_url = original_pdf_url.strip()

    if not original_pdf_url:
        return {
            "status": "failed",
            "title": paper.get("title"),
            "message": "No PDF URL available.",
        }

    if not isinstance(original_pdf_url, str) or not original_pdf_url.startswith(
        ("http://", "https://")
    ):
        return {
            "status": "failed",
            "title": paper.get("title"),
            "message": "Invalid PDF URL.",
        }

    # Papers already in the library are reported as duplicates straight
    # away instead of being downloaded again just to compare file hashes.
    try:
        existing = find_existing_document(
            pdf_url=original_pdf_url,
            external_id=paper.get("external_id"),
            title=paper.get("title"),
        )
    except Exception as error:
        # The lookup is only a shortcut; downloading still detects duplicates.
        print(f"Existing-document lookup failed: {error}")
        existing = None

    if existing:
        print(f"Already in library, skipping download: {paper.get('title')}")
        return {
            "status": "duplicate",
            "title": paper.get("title"),
            "document_id": existing["document_id"],
            "filename": existing["original_filename"],
            "source_name": existing["source_name"],
        }

    file_path = DOWNLOAD_DIR / create_filename(paper)
    # Unique per download: two papers that map to the same file name can be
    # downloaded at the same time without writing into one another's file.
    temporary_path = temporary_path_for(file_path)
    successful_pdf_url = None
    file_hash = None
    reasons = []  # why each URL failed, for the message

    def note_failure():
        reason = last_failure_reason()
        if reason and reason not in reasons:
            reasons.append(reason)

    def with_reasons(message):
        return f"{message.rstrip('.')}: {'; '.join(reasons[:3])}." if reasons else message

    try:
        # STEP 1: Attempt the original PDF URL
        print(f"Attempting original PDF URL: {original_pdf_url}")

        file_hash = download_pdf_to_temp(original_pdf_url, temporary_path)

        if file_hash:
            successful_pdf_url = original_pdf_url
            print("Original PDF download successful.")
        else:
            note_failure()
            temporary_path.unlink(missing_ok=True)

            # STEP 2: Discover alternative PDF URLs
            print(
                "Original PDF unavailable or invalid. "
                "Searching alternative OA locations..."
            )

            alternative_pdf_urls = find_alternative_pdf_urls(paper)

            if not alternative_pdf_urls:
                return {
                    "status": "failed",
                    "title": paper.get("title"),
                    "message": with_reasons(
                        "Original PDF unavailable. "
                        "No alternative Open Access PDFs found."
                    ),
                }

            # STEP 3: Try alternative URLs sequentially
            for alternative_url in alternative_pdf_urls:
                if alternative_url == original_pdf_url:
                    continue

                print(f"Trying alternative PDF URL: {alternative_url}")
                temporary_path.unlink(missing_ok=True)

                file_hash = download_pdf_to_temp(alternative_url, temporary_path)

                if file_hash:
                    successful_pdf_url = alternative_url
                    print("Alternative PDF download successful.")
                    break

                note_failure()
                temporary_path.unlink(missing_ok=True)

            if not successful_pdf_url:
                return {
                    "status": "failed",
                    "title": paper.get("title"),
                    "message": with_reasons(
                        "Original PDF unavailable. All discovered "
                        "alternative URLs failed or returned invalid PDFs."
                    ),
                }

        # STEP 4: Store the validated PDF (never overwriting a different one)
        stored_path = file_storage.save_new_file(
            file_storage.PAPERS, file_path.name, temporary_path, file_hash
        )

        # STEP 5: Normalize publication date
        published_date = paper.get("published_date")

        if isinstance(published_date, str):
            try:
                published_date = date.fromisoformat(published_date[:10])
            except ValueError:
                published_date = None

        # STEP 6: Resolve a meaningful source name
        source_name = infer_source_name(paper, successful_pdf_url)

        print(f"Resolved document source: {source_name}")

        # STEP 7: Register metadata in PostgreSQL
        result = save_document_metadata(
            file_path=stored_path,
            pdf_url=successful_pdf_url,
            source_name=source_name,
            title=paper.get("title"),
            abstract=paper.get("abstract"),
            authors=paper.get("authors"),
            published_date=published_date,
            external_id=paper.get("external_id"),
            source_url=paper.get("source_url"),
            matched_keywords=paper.get("matched_keywords"),
            doi=paper.get("doi"),
            file_hash=file_hash,
        )

        return {
            "status": result["status"],
            "title": paper.get("title"),
            "document_id": result.get("document_id"),
            "filename": file_storage.file_name(stored_path),
            "source_name": source_name,
        }

    except SaveFailed:
        # The server's disk, not the paper: say so instead of "PDF unavailable".
        return {
            "status": "failed",
            "title": paper.get("title"),
            "message": "The PDF was downloaded but " + (last_failure_reason() or "could not be saved on the server") + ".",
        }

    except Exception as error:
        print(f"Paper processing failed: {error}")

        return {
            "status": "failed",
            "title": paper.get("title"),
            "message": f"{type(error).__name__}: {error}" if str(error) else type(error).__name__,
        }

    finally:
        temporary_path.unlink(missing_ok=True)

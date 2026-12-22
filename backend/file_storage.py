"""
Where Ideoscribe keeps its files: PDFs of the library, figure images and
PDFs uploaded by users.

STORAGE_MODE in backend/.env chooses the place:

* ``local`` (default): folders on this computer.
* ``r2``: a private Cloudflare R2 bucket (live site). Files are copied to a
  temporary folder only while they are being read.

The database stores a short name, the same in both modes::

    papers/<file name>.pdf      library PDFs        (local: backend/downloads)
    figures/<file name>.png     figure images       (local: FIGURE_STORAGE_DIR)
    workspace/<sha256>.pdf      PDFs of users       (local: RESEARCH_WORKSPACE_STORAGE_DIR)

Older rows hold absolute paths such as ``C:\\...\\downloads\\x.pdf``. They keep
working: the file is used when it exists, otherwise it is looked up by name.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import tempfile
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")

PAPERS = "papers"
FIGURES = "figures"
WORKSPACE = "workspace"

PAPERS_DIR = BACKEND_DIR / "downloads"

# One area and one plain file name: nothing that could leave the folder.
_SAFE_NAME = re.compile(r"""^(papers|figures|workspace)/(?!\.\.?$)[^/\\:*?"<>|\x00-\x1f]{1,255}$""")

_CONTENT_TYPES = {".pdf": "application/pdf", ".png": "image/png"}
_CHUNK_SIZE = 1024 * 1024

# Names are chosen and taken under this lock, so two files saved at the same
# time never overwrite each other.
_name_lock = threading.Lock()


class StorageError(OSError):
    """The file storage could not be reached or is not set up."""


# --------------------------------------------------
# Settings
# --------------------------------------------------


def storage_mode():
    mode = (os.getenv("STORAGE_MODE") or "local").strip().lower()
    if mode not in ("local", "r2"):
        raise StorageError(f"STORAGE_MODE must be 'local' or 'r2', not '{mode}'.")
    return mode


def is_remote():
    return storage_mode() == "r2"


def check_settings():
    """Raise StorageError when the chosen mode is not fully set up."""
    if is_remote():
        _r2()


# --------------------------------------------------
# Names
# --------------------------------------------------


def is_stored_name(value):
    return bool(_SAFE_NAME.match(str(value or "")))


def stored_name(area, filename):
    """The short name of a file, e.g. papers/abc.pdf."""
    name = f"{area}/{filename}"
    if not is_stored_name(name):
        raise ValueError(f"Not a safe file name: {name!r}")
    return name


def file_name(stored):
    """Last part of a short name, or of a Windows or Linux path."""
    return str(stored).replace("\\", "/").rsplit("/", 1)[-1]


def _area_dir(area):
    if area == PAPERS:
        return PAPERS_DIR
    if area == FIGURES:
        from ingestion.figures import config

        return Path(config.FIGURE_STORAGE_DIR)

    from adapters.storage.research_documents import research_storage_root

    return research_storage_root()


def _local_path(name):
    if not is_stored_name(name):
        raise ValueError(f"Not a safe file name: {name!r}")
    area, filename = name.split("/", 1)
    return _area_dir(area) / filename


def resolve_local(stored, area=PAPERS):
    """
    Path on this computer for a value from the database, in either mode.

    When the file is missing, the stored location is returned so the usual
    "file not found" error names it.
    """
    stored = str(stored)

    if is_stored_name(stored):
        return str(_local_path(stored))

    # An older absolute path; the project folder may have been moved since.
    name = f"{area}/{file_name(stored)}"
    if not Path(stored).exists() and is_stored_name(name) and _local_path(name).exists():
        return str(_local_path(name))

    return stored


def resolve(stored, area=PAPERS):
    """
    What to open for a value from the database: a path on this computer, or
    the short name when the file has to come from R2. Never contacts R2.
    """
    stored = str(stored)

    if not is_remote():
        return resolve_local(stored, area)

    # An older absolute path still works on the computer it belongs to.
    if is_stored_name(stored) or Path(stored).exists():
        return stored

    name = f"{area}/{file_name(stored)}"
    return name if is_stored_name(name) else stored


# --------------------------------------------------
# Cloudflare R2
# --------------------------------------------------


class R2Storage:
    """The few bucket operations Ideoscribe needs."""

    def __init__(self, client, bucket):
        self.client = client
        self.bucket = bucket

    @classmethod
    def from_env(cls):
        endpoint = (os.getenv("R2_ENDPOINT_URL") or "").strip()
        required = ["R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"]
        if not endpoint:
            required.append("R2_ACCOUNT_ID")

        values = {name: (os.getenv(name) or "").strip() for name in required}
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise StorageError(
                f"STORAGE_MODE=r2 also needs {', '.join(missing)} in backend/.env."
            )

        try:
            import boto3
            from botocore.config import Config
        except ImportError as error:
            raise StorageError(
                "STORAGE_MODE=r2 needs boto3: pip install -r requirements.txt"
            ) from error

        client = boto3.session.Session().client(
            "s3",
            endpoint_url=endpoint or f"https://{values['R2_ACCOUNT_ID']}.r2.cloudflarestorage.com",
            aws_access_key_id=values["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=values["R2_SECRET_ACCESS_KEY"],
            region_name="auto",
            config=Config(
                connect_timeout=10,
                read_timeout=60,
                retries={"max_attempts": 4, "mode": "standard"},
                max_pool_connections=20,
                # Uploads are checked with Content-MD5 (see put).
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        return cls(client, values["R2_BUCKET"])

    @contextmanager
    def _errors(self, name):
        """Turn library errors into FileNotFoundError or StorageError."""
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            yield
        except ClientError as error:
            code = str(error.response.get("Error", {}).get("Code", ""))
            if code in ("404", "NoSuchKey", "NotFound"):
                raise FileNotFoundError(f"File not found in storage: {name}") from error
            raise StorageError(f"File storage refused the request ({code}): {name}") from error
        except BotoCoreError as error:
            raise StorageError(
                f"File storage could not be reached ({type(error).__name__}): {name}"
            ) from error

    def info(self, name):
        """{"size", "sha256"} of a file, or None when it does not exist."""
        try:
            with self._errors(name):
                head = self.client.head_object(Bucket=self.bucket, Key=name)
        except FileNotFoundError:
            return None
        return {
            "size": head["ContentLength"],
            "sha256": (head.get("Metadata") or {}).get("sha256"),
        }

    def put(self, name, stream):
        """Upload a seekable binary stream. R2 rejects it if it arrives damaged."""
        sha256, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
        for chunk in iter(lambda: stream.read(_CHUNK_SIZE), b""):
            sha256.update(chunk)
            md5.update(chunk)
        stream.seek(0)

        with self._errors(name):
            self.client.put_object(
                Bucket=self.bucket,
                Key=name,
                Body=stream,
                ContentType=_CONTENT_TYPES.get(Path(name).suffix.lower(), "application/octet-stream"),
                ContentMD5=base64.b64encode(md5.digest()).decode(),
                Metadata={"sha256": sha256.hexdigest()},
            )

    def chunks(self, name):
        with self._errors(name):
            body = self.client.get_object(Bucket=self.bucket, Key=name)["Body"]
            with body:
                yield from body.iter_chunks(_CHUNK_SIZE)

    def delete(self, name):
        with self._errors(name):
            self.client.delete_object(Bucket=self.bucket, Key=name)

    def names(self, prefix):
        with self._errors(prefix):
            pages = self.client.get_paginator("list_objects_v2").paginate(
                Bucket=self.bucket, Prefix=prefix
            )
            return [item["Key"] for page in pages for item in page.get("Contents", [])]


_r2_storage = None
_r2_lock = threading.Lock()


def _r2():
    """The shared R2 connection (safe to use from several threads)."""
    global _r2_storage
    with _r2_lock:
        if _r2_storage is None:
            _r2_storage = R2Storage.from_env()
        return _r2_storage


# --------------------------------------------------
# Save, read, delete (short names)
# --------------------------------------------------


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_bytes(name, data):
    """Save data under a short name, replacing what is there."""
    path = _local_path(name)  # also checks the name

    if is_remote():
        import io

        _r2().put(name, io.BytesIO(data))
        return name

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return name


def save_new_file(area, filename, source, sha256):
    """
    Save the file at source and return its short name.

    A different file that already has the name is never overwritten (a
    document may use it): the new one gets a numbered name instead. The same
    file is reused. In local mode source is moved; in r2 mode it is uploaded
    and the caller removes it.
    """
    source, wanted = Path(source), Path(filename)

    with _name_lock:
        number = 1
        name = stored_name(area, wanted.name)

        while True:
            existing = _existing_sha256(name)
            if existing is None:
                break
            if existing == sha256:
                return name
            number += 1
            name = stored_name(area, f"{wanted.stem}_{number}{wanted.suffix}")

        if is_remote():
            with open(source, "rb") as stream:
                _r2().put(name, stream)
        else:
            path = _local_path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, path)

        return name


def _existing_sha256(name):
    """Hash of the file with this name; None if there is none, "" if unknown."""
    if is_remote():
        info = _r2().info(name)
        return None if info is None else info["sha256"] or ""

    path = _local_path(name)
    if not path.exists():
        return None
    try:
        return file_sha256(path)
    except OSError:
        return ""


def exists(name):
    if is_remote():
        return _r2().info(name) is not None
    return _local_path(name).is_file()


def size(name):
    """Size in bytes; FileNotFoundError when the file does not exist."""
    if is_remote():
        info = _r2().info(name)
        if info is None:
            raise FileNotFoundError(f"File not found in storage: {name}")
        return info["size"]
    return _local_path(name).stat().st_size


def read_bytes(name):
    if is_remote():
        return b"".join(_r2().chunks(name))
    return _local_path(name).read_bytes()


def delete(name):
    """Delete a file; deleting one that is already gone is fine."""
    path = _local_path(name)
    if is_remote():
        _r2().delete(name)
    else:
        path.unlink(missing_ok=True)


def names_starting_with(prefix):
    """Short names that start with prefix, e.g. "figures/<document id>_"."""
    area, start = prefix.split("/", 1)
    if is_remote():
        return _r2().names(prefix)
    directory = _area_dir(area)
    if not directory.is_dir():
        return []
    return [f"{area}/{path.name}" for path in directory.iterdir() if path.name.startswith(start)]


# --------------------------------------------------
# Reading with libraries that need a real file
# --------------------------------------------------


class LocalFiles:
    """
    Gives stored files a path on this computer while they are being used::

        with LocalFiles() as files:
            path = files.path(document.file_path)

    In r2 mode each file is downloaded once to a temporary folder, which is
    removed at the end. Files already on this computer are used directly and
    never removed.
    """

    def __init__(self):
        self._directory = None
        self._paths = {}

    def path(self, stored, area=PAPERS):
        location = resolve(stored, area)

        if not (is_remote() and is_stored_name(location)):
            return Path(location)

        if location not in self._paths:
            if self._directory is None:
                self._directory = Path(tempfile.mkdtemp(prefix="ideoscribe_"))
            folder = self._directory / str(len(self._paths))
            folder.mkdir(exist_ok=True)
            target = folder / file_name(location)
            with open(target, "wb") as stream:
                for chunk in _r2().chunks(location):
                    stream.write(chunk)
            self._paths[location] = target

        return self._paths[location]

    def close(self):
        if self._directory is not None:
            shutil.rmtree(self._directory, ignore_errors=True)
        self._directory, self._paths = None, {}

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        self.close()

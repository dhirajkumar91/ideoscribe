# API of the live site. Built and started by deploy/compose.yaml.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/opt/huggingface \
    PIP_DEFAULT_TIMEOUT=60 \
    PIP_RETRIES=10 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Downloads are kept in a build cache, so a build that stops can continue.
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

# Put the reranking model in the image, so the server does not download it at
# every start. Copied first, so other code changes do not repeat the download.
COPY retrieval/reranker.py /tmp/reranker.py
RUN python -c "import sys; sys.path.insert(0, '/tmp'); import reranker; reranker.CrossEncoderModel()"
ENV HF_HUB_OFFLINE=1

COPY . .

# Run without root rights. Only /data (kept) and downloads (temporary) are writable.
RUN useradd --create-home app \
    && mkdir -p /data downloads \
    && chown app:app /data downloads
USER app

EXPOSE 8000

# One worker: visitor limits and processing status are kept in memory.
# Only Caddy can reach this port, so its X-Forwarded-For header is trusted;
# without it every visitor would share one search limit.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]

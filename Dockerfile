FROM python:3.11-slim-bookworm

ARG INSTALL_OCR=false
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/data \
    FASTEMBED_CACHE_PATH=/app/model-cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && if [ "$INSTALL_OCR" = "true" ]; then apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng; fi \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 policy \
    && mkdir -p /app/data /app/model-cache \
    && chown -R policy:policy /app

WORKDIR /app
COPY --chown=policy:policy pyproject.toml ./
COPY --chown=policy:policy app/ app/
COPY --chown=policy:policy evals/ evals/
COPY --chown=policy:policy samples/ samples/
RUN pip install .

USER policy
RUN python -c "from app.ingest.indexer import FastEmbedder; FastEmbedder().passages(['PolicyPilot model warmup'])"
ENV FASTEMBED_LOCAL_FILES_ONLY=true

EXPOSE 7860
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-7860}\" --no-access-log"]

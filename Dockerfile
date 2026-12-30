# syntax=docker/dockerfile:1
# One image for the app, the worker and the demo seed. Base images come from versions.env
# through the Makefile, Compose and CI.
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie
ARG NODE_IMAGE=node:22.23.5-trixie

FROM ${NODE_IMAGE} AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM ${PYTHON_IMAGE} AS app
ENV PYTHONPATH=/srv PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# Tesseract (English and Arabic) reads scanned doctor notes; nothing else is installed.
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-ara \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 claimmend
WORKDIR /srv
COPY requirements.txt ./
RUN pip install -r requirements.txt
COPY alembic.ini ./
COPY migrations/ migrations/
COPY config/ config/
COPY claimmend/ claimmend/
# The synthetic data generator, simulated insurers and eval harness: used by the demo seed and
# `make demo-month`. They hold no real data and do nothing unless called.
COPY synth/ synth/
COPY simulator/ simulator/
COPY evals/ evals/
COPY --from=web /web/dist web/dist
RUN mkdir -p /srv/data /srv/his/outbox /srv/his/staging && chown -R claimmend /srv/data /srv/his
USER claimmend
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["sh", "-c", "python -m claimmend.migrate upgrade && uvicorn claimmend.api.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]

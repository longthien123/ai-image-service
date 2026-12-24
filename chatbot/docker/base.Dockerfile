# syntax=docker/dockerfile:1.7
# Base image: Python runtime + third-party dependencies + ONNX models.
# Rebuild only when dependencies or models change; app images build FROM it.
#
#   docker build -f docker/base.Dockerfile -t chatbot-base:0.1.0 .

FROM python:3.12-slim-bookworm AS build

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /venv
COPY requirements/base.txt /tmp/base.txt
RUN /venv/bin/pip install -r /tmp/base.txt

# Models: multilingual-e5-small (int8 ONNX) + deberta prompt-injection (ONNX).
ARG FULL_PRECISION_EMBEDDING=false
# false -> image ~0.5 GB instead of ~1.2 GB; English injections then rely on rules only.
ARG INCLUDE_INJECTION_MODEL=true
COPY packages/chatbot-core /tmp/chatbot-core
RUN /venv/bin/pip install --no-deps /tmp/chatbot-core && \
    EXTRA="" && \
    if [ "$FULL_PRECISION_EMBEDDING" = "true" ]; then EXTRA="$EXTRA --full-precision-embedding"; fi && \
    if [ "$INCLUDE_INJECTION_MODEL" != "true" ]; then EXTRA="$EXTRA --skip-injection-model"; fi && \
    /venv/bin/chatbot download-models --target /models $EXTRA && \
    rm -rf /models/*/.cache && \
    /venv/bin/pip uninstall -y chatbot-core

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* && \
    groupadd --gid 10001 app && useradd --uid 10001 --gid app --no-create-home app
COPY --from=build /venv /venv
COPY --from=build /models /models
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 MODELS_DIR=/models HF_HUB_OFFLINE=1

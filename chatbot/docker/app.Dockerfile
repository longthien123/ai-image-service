# syntax=docker/dockerfile:1.7
# App image: chatbot-core + service + one project's config/documents.
# Small and fast to rebuild; reuses the heavy base image.
#
#   docker build -f docker/app.Dockerfile -t chatbot:dev .
#   docker build -f docker/app.Dockerfile --build-arg PROJECT_DIR=path/to/other-project -t other-chatbot .

ARG BASE_IMAGE=chatbot-base:0.1.0
FROM ${BASE_IMAGE}

COPY packages/chatbot-core /src/chatbot-core
COPY service /src/service
RUN pip install --no-cache-dir --no-deps /src/chatbot-core /src/service && rm -rf /src

ARG PROJECT_DIR=auctionhub
WORKDIR /app
COPY --chown=app:app ${PROJECT_DIR} /app/project

USER 10001
ENV CHATBOT_CONFIG=/app/project/project.yaml PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)"
CMD ["uvicorn", "chatbot_service.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--workers", "1"]

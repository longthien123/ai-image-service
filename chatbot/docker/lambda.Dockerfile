# syntax=docker/dockerfile:1.7
# Chatbot AuctionHub chạy trên AWS Lambda (container image, arm64) qua Lambda Web Adapter.
# Giữ nguyên app FastAPI; theo cùng mẫu với Dockerfile.lambda / Dockerfile.recommend.lambda của repo.
#
# Build & push (context là thư mục chatbot/):
#   docker buildx build --platform linux/arm64 --provenance=false -f docker/lambda.Dockerfile \
#     -t <ACCOUNT_ID>.dkr.ecr.ap-southeast-1.amazonaws.com/auctionhub/chatbot:v1 --push .
# Hoặc dùng scripts/deploy-lambda.ps1 (build, push, tạo/cập nhật function).
# Build context được lọc bởi docker/lambda.Dockerfile.dockerignore.
#
# Khác bản chạy local:
# - Không kèm model deberta (chỉ dùng cho tiếng Anh, ~700 MB): câu tấn công được chặn bằng luật.
# - Lưu trữ / cache / rate limit dùng bộ nhớ; tài liệu được embedding lại mỗi lần cold start (vài giây).
FROM public.ecr.aws/docker/library/python:3.12-slim

COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:0.9.1 /lambda-adapter /opt/extensions/lambda-adapter

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements/lambda.txt /tmp/requirements.txt
# onnxruntime 1.20.x crash trên Lambda arm64 ("Error in cpuinfo"), nên ghim bản mới như Dockerfile.lambda.
ARG ONNXRUNTIME_VERSION=1.32.0
RUN pip install -r /tmp/requirements.txt "onnxruntime==${ONNXRUNTIME_VERSION}"

COPY packages/chatbot-core /tmp/chatbot-core
COPY service /tmp/service
RUN pip install --no-deps /tmp/chatbot-core /tmp/service && rm -rf /tmp/chatbot-core /tmp/service

# Model embedding (int8) đóng sẵn trong image: cold start không tải qua mạng.
COPY models/multilingual-e5-small/onnx/ /models/multilingual-e5-small/onnx/
COPY auctionhub/ /app/auctionhub/
# Embedding tài liệu tính sẵn trên máy build (scripts/deploy-lambda.ps1 tạo build/embed-cache.npz):
# Lambda chỉ cho phần khởi tạo 10 giây, embedding lại toàn bộ tài liệu lúc cold start vượt giới hạn đó.
# Không tính trong Docker vì onnxruntime crash khi build arm64 bằng giả lập qemu.
# Lúc chạy chỉ đọc lại file này; đoạn tài liệu nào thay đổi mới được embedding lại.
COPY build/embed-cache.npz /app/embed-cache.npz
# Lambda chạy bằng user thường: mở quyền đọc cho mọi file.
RUN chmod -R a+rX /models /app

ENV CHATBOT_EMBED_CACHE=/app/embed-cache.npz \
    CHATBOT_CONFIG=/app/auctionhub/project.yaml \
    MODELS_DIR=/models \
    STORE_BACKEND=memory \
    CACHE_BACKEND=memory \
    RATELIMIT_BACKEND=memory \
    TRUST_USER_ID_HEADER=true \
    GUARDRAIL_REQUIRE_MODEL=false \
    HF_HUB_OFFLINE=1 \
    HF_HOME=/tmp/hf \
    TOKENIZERS_PARALLELISM=false \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000 \
    AWS_LWA_PORT=8000 \
    AWS_LWA_READINESS_CHECK_PATH=/healthz

EXPOSE 8000

CMD ["uvicorn", "chatbot_service.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

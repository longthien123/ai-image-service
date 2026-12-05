# AuctionHub AI Image Service

Microservice Python (FastAPI + ONNX Runtime + Pillow) kiểm tra ảnh thật / ảnh do AI tạo cho nền tảng AuctionHub.

## 1. Cấu trúc & Biến môi trường
- `AI_MODEL_PATH`: Đường dẫn file `.onnx` trong container/máy (mặc định `/app/models/legacy_xception_ai_detector.onnx`).
- `AI_PREPROCESS_CONFIG_PATH`: Đường dẫn `preprocess_config.json` (mặc định `/app/models/preprocess_config.json`).
- `AI_MODEL_URL`: Link tải file `.onnx` từ **GitHub Releases** (hoặc S3/Hugging Face) khi chưa có file local tại `AI_MODEL_PATH`.
- `AI_MODEL_AUTH_TOKEN`: Token (`GITHUB_TOKEN`) nếu GitHub Release nằm trong **Private repo**.
- `AI_THRESHOLD`: Ngưỡng xác suất chặn ảnh AI (mặc định `0.85` = 85%).

## 2. Cách lưu model lên GitHub Releases (không đẩy `.onnx` lên Git)
1. Vào repository trên GitHub → chọn **Releases** → **Draft a new release**.
2. Tạo tag mới (ví dụ `v1.0.0`), kéo thả file `legacy_xception_ai_detector.onnx` vào mục **Attach binaries**.
3. Publish release, sau đó chuột phải vào file `.onnx` chọn **Copy link address**, ví dụ:
   `https://github.com/<owner>/<repo>/releases/download/v1.0.0/legacy_xception_ai_detector.onnx`
4. Truyền link này vào biến môi trường `AI_MODEL_URL` khi chạy trên AWS/server mới (khi chạy local bằng `docker compose`, hệ thống mount sẵn `./onnx:/app/models:ro` nên không cần tải lại).

## 3. Chạy local (không cần Docker)
```bash
cd ai-image-service
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set AI_MODEL_PATH=..\onnx\legacy_xception_ai_detector.onnx
set AI_PREPROCESS_CONFIG_PATH=..\onnx\preprocess_config.json
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

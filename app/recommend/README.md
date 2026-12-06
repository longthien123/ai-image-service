# ai-recommend-service (chức năng `recommend` trong repo ai-image-service)

Mỗi chức năng AI có thư mục con riêng trong các thư mục chung của repo:

| Thư mục | Nội dung |
|---|---|
| `app/recommend/` | Code FastAPI (`main.py`, `embedder.py`, `model_loader.py`), `.env.example` |
| `models/recommend/` | Mô hình tải về khi chạy local (không đẩy lên Git) |
| `tests/recommend/` | Test |
| `Dockerfile.recommend`, `requirements-recommend.txt` | Image và thư viện riêng của container recommend |

Dịch vụ AI sinh vector nội dung sản phẩm (tên, thương hiệu, mô tả) cho tính năng **"Phiên tương tự"** của AuctionHub.
Dùng mô hình đa ngôn ngữ [`intfloat/multilingual-e5-small`](https://huggingface.co/intfloat/multilingual-e5-small) (vector 384 chiều, đã chuẩn hóa L2, nên tích vô hướng = cosine).

## API

| Endpoint | Request | Response |
|---|---|---|
| `GET /health` | | `{"status":"ok","modelLoaded":true,"model":"intfloat/multilingual-e5-small","dimension":384}`; 503 khi mô hình chưa nạp xong |
| `POST /embed` | `{"items":[{"id":1004,"name":"...","brand":"Omega","description":"..."}]}` | `{"model":"...","dimension":384,"items":[{"id":1004,"embedding":[0.01, ...]}]}` |

Kiểm tra dữ liệu của `/embed`:
- 400: danh sách rỗng, vượt `AI_MAX_BATCH` mục, hoặc có mục mà cả tên, thương hiệu, mô tả đều trống.
- 503: mô hình chưa nạp.

Văn bản đưa vào mô hình: `"query: " + "tên. thương_hiệu. mô_tả[:AI_MAX_TEXT_CHARS]"` (bỏ phần rỗng).

## Cấu hình (`app/recommend/.env.example`, chép thành `app/recommend/.env` khi chạy local)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `AI_EMB_MODEL` | `intfloat/multilingual-e5-small` | Tên mô hình trên Hugging Face |
| `AI_EMB_MODEL_PATH` | `/app/models/recommend/multilingual-e5-small` | Thư mục mô hình tải sẵn; ưu tiên nếu tồn tại (chạy offline) |
| `HF_HOME` | `/app/models/recommend/hf-cache` | Cache khi tải từ Hugging Face |
| `AI_MAX_TEXT_CHARS` | `1500` | Số ký tự tối đa của mô tả |
| `AI_MAX_BATCH` | `64` | Số mục tối đa mỗi lần gọi `/embed` |

## Chạy bằng Docker (khuyến nghị)

Dịch vụ chạy chung project Docker `auctionaisystem` với `ai-image-service`, file compose nằm ở repo backend:

```bash
cd ../be-auction-platform   # từ thư mục gốc repo ai-image-service
docker compose -f src/main/docker/ai-services.yml up -d --build ai-recommend-service
curl http://localhost:8001/health
```

Mô hình được tải sẵn lúc build image, container chạy ở cổng 8000 bên trong và mở ra máy ở **8001**.
Bên Spring bật bằng `AI_RECOMMEND_ENABLED=true` (mặc định `AI_RECOMMEND_SERVICE_URL=http://localhost:8001`).

## Chạy local

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-recommend.txt
AI_EMB_MODEL_PATH=models/recommend/multilingual-e5-small HF_HOME=models/recommend/hf-cache   uvicorn app.recommend.main:app --port 8001
```

## Test

Chạy từ thư mục gốc repo. Test dùng mô hình giả nên không cần torch hay tải mô hình:

```bash
pip install fastapi httpx numpy pytest
python -m pytest -q tests/recommend
```

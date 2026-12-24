# AuctionHub Chatbot

Trợ lý hỏi đáp cho website đấu giá AuctionHub. Nó trả lời ba loại câu hỏi:

- **Tài liệu của AuctionHub** (hướng dẫn sử dụng, điều khoản, quy chế đấu giá...): trả lời có trích dẫn nguồn.
- **Pháp luật Việt Nam nói chung**: model tự trả lời, kèm câu miễn trừ trách nhiệm.
- **Câu ngoài phạm vi**: từ chối bằng câu trả lời cố định.

Model dùng là Viettel AI, hoặc bất kỳ endpoint nào theo chuẩn OpenAI. Code được chuyển từ `chatbot-kit`. Kiến trúc lõi xem ở [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Vị trí trong hệ thống

```
FE (fe-auction-platform)  ChatbotWidget: nút nổi góc phải, có ở mọi trang dùng MainLayout
   │  POST /api/chatbot/chat {message, sessionId}
   ▼
BE (be-auction-platform)  ChatbotController + ChatbotClient
   │  công khai (cả khách); gắn X-User-Id = user:<id> | guest:<ip>
   │  POST http://localhost:8002/v1/chat
   ▼
chatbot (thư mục này)     FastAPI, cổng 8002
   │  guardrail → router → tìm tài liệu → trả lời + kiểm tra trích dẫn → cache
   ▼
Viettel AI                {LLM_BASE_URL}/chat/completions
```

## Cấu trúc

```
chatbot/
├── auctionhub/              CẤU HÌNH CỦA AUCTIONHUB
│   ├── project.yaml         tên trợ lý, chủ đề, model, ngưỡng, backend lưu trữ
│   └── docs/                ← đặt tài liệu thật ở đây (.md .txt .html .pdf .docx)
├── packages/chatbot-core/   thư viện lõi (guardrails, retrieval, grounding, cache, ratelimit, llm)
├── service/                 FastAPI: /v1/chat, /readyz, /healthz, /v1/admin/reindex, trang thử /
├── scripts/
│   ├── run-local.ps1        chạy local (tự đọc .env, tự bật LLM giả lập nếu chưa có key)
│   └── fake_llm.py          LLM giả lập theo chuẩn OpenAI
├── project/                 bộ tài liệu MẪU của chatbot-kit (dùng cho tests/ và eval/)
├── tests/                   pytest (63 test, dùng LLM giả)
├── eval/                    bộ câu hỏi đánh giá + run_eval.py
├── docker/, deploy/         image base/app + docker-compose (Valkey + Postgres/pgvector)
├── models/                  model ONNX (gitignored, tải bằng `chatbot download-models`)
└── .env.example
```

## Chạy local

Chạy các lệnh dưới đây từ thư mục `ai-image-service`.

**1. Cài đặt (một lần)**

```powershell
py -3.13 -m venv chatbot/.venv
```

```powershell
chatbot/.venv/Scripts/pip install -e "chatbot/packages/chatbot-core[all]" -e chatbot/service pytest
```

```powershell
chatbot/.venv/Scripts/chatbot download-models --target chatbot/models
```

**2. Khai báo key Viettel**

```powershell
copy chatbot\.env.example chatbot\.env
```

Mở `chatbot/.env`, điền `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`. Nếu để trống, chatbot sẽ chạy bằng LLM giả lập.

**3. Chạy service** (cổng 8002)

```powershell
powershell -ExecutionPolicy Bypass -File chatbot/scripts/run-local.ps1
```

Trong `D:\DATN\.claude\launch.json` đã có sẵn cấu hình tên `chatbot`.

**4. Kiểm tra**

- Mở http://localhost:8002 để dùng trang thử có sẵn của service.
- Chạy BE (`CHATBOT_SERVICE_URL` mặc định là `http://localhost:8002`) và FE, rồi bấm nút chat ở góc phải dưới.

Chạy test:

```powershell
cd chatbot; .venv\Scripts\python -m pytest
```

## Thêm tài liệu (điều khoản, hướng dẫn sử dụng...)

1. Chép file vào `auctionhub/docs/`. Nên dùng Markdown có front matter, và chia mục bằng `##` hoặc theo "Điều 1.", "Chương I":

   ```markdown
   ---
   title: Điều khoản sử dụng AuctionHub
   version: 2026-12-01
   ---

   ## Điều 1. Phạm vi áp dụng
   ...
   ```

2. Khởi động lại service. Nếu không muốn khởi động lại, đặt `ADMIN_TOKEN` trong `.env` rồi gọi lệnh nạp lại:

   ```powershell
   curl.exe -X POST http://localhost:8002/v1/admin/reindex -H "Authorization: Bearer <ADMIN_TOKEN>"
   ```

3. `GET /readyz` báo `documents_indexed: true` nghĩa là tài liệu đã được nạp.
4. Thêm câu hỏi thật vào `eval/dataset.jsonl`, chạy `python eval/run_eval.py --config auctionhub/project.yaml`, rồi chỉnh ngưỡng `router` và `grounding` nếu cần.

Khi chưa có tài liệu: câu hỏi về website sẽ trả `ABSTAINED` ("Tài liệu hiện có chưa đủ thông tin"). Câu hỏi pháp luật và câu ngoài phạm vi vẫn hoạt động bình thường.

## Nếu API Viettel khác chuẩn OpenAI

Sửa phần `llm` trong `auctionhub/project.yaml`:

- Header xác thực không phải `Authorization: Bearer`: đặt `auth_header`, `auth_prefix`.
- Endpoint báo lỗi với `response_format`: đặt `LLM_JSON_MODE=false` trong `.env`.
- Cần thêm tham số trong body: dùng `extra_body`.

## Biến môi trường phía BE

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `CHATBOT_ENABLED` | `true` | `false` thì BE luôn trả `FALLBACK` |
| `CHATBOT_SERVICE_URL` | `http://localhost:8002` | Địa chỉ chatbot service |
| `CHATBOT_TIMEOUT_MS` | `60000` | Timeout mỗi câu hỏi (có thể gọi model 2 lần) |

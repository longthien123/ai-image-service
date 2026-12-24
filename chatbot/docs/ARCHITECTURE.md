# Kiến trúc chatbot-kit

Chatbot hỏi đáp gồm hai mảng: **tài liệu của dự án** (hướng dẫn sử dụng, điều khoản, trách nhiệm pháp lý) và **pháp luật Việt Nam nói chung** (model tự trả lời bằng kiến thức có sẵn). Các lớp an toàn được chuyển từ `techx_ai_common` của TechX Corp Platform sang và chỉnh lại cho tiếng Việt.

## 1. Ba lớp đóng gói

| Lớp | Thư mục | Đổi khi nào | Dùng lại thế nào |
|---|---|---|---|
| Thư viện lõi | `packages/chatbot-core` | Khi sửa logic an toàn, tìm kiếm | `pip install chatbot-core[...]`, gọi `build_pipeline(cfg).ask(...)` |
| Service HTTP | `service/` | Khi đổi API | Dự án dùng ngôn ngữ bất kỳ gọi `POST /v1/chat` |
| Cấu hình dự án | `project/` | Mỗi dự án một bản | Copy thư mục, sửa `project.yaml` + `docs/` |

Docker có hai tầng:

- `docker/base.Dockerfile` chứa Python, thư viện và model ONNX. Image này nặng và ít khi phải build lại.
- `docker/app.Dockerfile` build từ image base, chỉ thêm code và thư mục `project/`. Mỗi dự án có một image app riêng, nhưng dùng chung image base.

## 2. Luồng xử lý một câu hỏi

```
POST /v1/chat
 │
 ├─ 1. Rate limit            ratelimit.py      cooldown 2s + 10 câu/phút/client (Valkey; fail-open)
 ├─ 2. Guardrail đầu vào     guardrails/       độ dài → prompt injection → che PII
 │        injection: luật EN+VN (có/không dấu, base64) + deberta ONNX (chỉ văn bản tiếng Anh)
 │        PII: email, SĐT VN, CCCD/CMND, thẻ (Luhn), số tài khoản
 ├─ 3. Embedding câu hỏi     embeddings.py     multilingual-e5-small ONNX, 384 chiều, "query: "
 ├─ 4. Router                router.py         độ gần tài liệu ≥ 0,88 → docs
 │                                             không thì LLM phân loại docs / legal / out_of_scope
 │                                             LLM lỗi → luật từ khóa
 ├─ 5. Semantic cache        cache.py          khớp chính xác → KNN vector (Valkey FT.SEARCH)
 │        phạm vi: dự án + route + hash tài liệu + phiên bản prompt + model + embedding
 │        câu hỏi có PII không bao giờ được cache
 ├─ 6a. docs   → retrieval (BM25 + vector, RRF, adaptive-k) → LLM trả JSON {answer, claims[sources]}
 │             → ClaimValidator: nguồn phải có thật → số liệu phải có trong nguồn → độ khớp nội dung
 │             → không còn ý hợp lệ thì ABSTAINED
 ├─ 6b. legal  → LLM trả lời từ kiến thức sẵn có → GENERAL_KNOWLEDGE, verified=false, kèm miễn trừ
 ├─ 6c. out_of_scope → câu trả lời cố định, không gọi model sinh câu trả lời
 ├─ 7. Guardrail đầu ra      canary token + đoạn 12 từ trùng system prompt → BLOCKED; PII → che
 ├─ 8. Lưu cache             chỉ GROUNDED / GENERAL_KNOWLEDGE (TTL 1 giờ / 10 phút)
 └─ 9. Telemetry             OpenTelemetry: span, token, chi phí, độ trễ, sự kiện guardrail/cache
                             không ghi nội dung câu hỏi/câu trả lời; user id băm HMAC
```

Trạng thái trả về (`ResponseStatus`):

| Trạng thái | Ý nghĩa |
|---|---|
| `GROUNDED` | Mỗi ý đều trích dẫn đoạn tài liệu của dự án (`verified=true`) |
| `GENERAL_KNOWLEDGE` | Pháp luật chung, model tự trả lời, chưa đối chiếu văn bản (`verified=false`) |
| `ABSTAINED` | Tài liệu không đủ căn cứ |
| `BLOCKED` | Guardrail chặn đầu vào hoặc đầu ra |
| `OUT_OF_SCOPE` | Ngoài phạm vi |
| `RATE_LIMITED` | Vượt giới hạn tần suất |
| `FALLBACK` | Model hoặc hệ thống phụ thuộc lỗi |

## 3. Thành phần hạ tầng

```
 Website của bạn ──HTTP──► chatbot (FastAPI, 1 container)
                              ├── ONNX: multilingual-e5-small (113 MB), deberta injection (705 MB, tùy chọn)
                              ├──► Viettel AI  (/chat/completions, chuẩn OpenAI)
                              ├──► Postgres + pgvector   (đoạn tài liệu + vector)
                              ├──► Valkey (valkey-bundle) (cache vector, rate limit)
                              └──► OTel Collector (tùy chọn) → Grafana / CloudWatch
```

Khi chạy local hoặc demo, có thể dùng `memory` cho store, cache và rate limit, nên không cần Postgres hay Valkey.

## 4. So với `techx_ai_common`

| Module gốc | Ở đây | Thay đổi chính |
|---|---|---|
| `guardrails.py` | `guardrails/` | Bỏ Presidio + spaCy `en_core_web_lg`, thay bằng regex PII Việt Nam. Thêm luật injection tiếng Việt và bản không dấu. Bỏ llm-guard + torch, chạy deberta qua ONNX và **chỉ áp cho văn bản tiếng Anh**. Thêm canary token và kiểm tra rò rỉ system prompt ở đầu ra. |
| `grounding.py` | `grounding.py` | Từ review sang đoạn tài liệu. Prompt tiếng Việt. Chuẩn hóa số kiểu `1.000.000`. Kiểm tra hỗ trợ bằng ngữ nghĩa HOẶC độ trùng từ (bỏ BM25 đơn lẻ vì quá dễ qua). |
| `retrieval.py` | `retrieval/` | Giữ thuật toán RRF + adaptive-k. Tách từ theo âm tiết + cặp âm tiết thay cho stemmer tiếng Anh. Có vector store (bộ nhớ / pgvector). |
| `semantic_cache.py` | `cache.py` | Phạm vi chung (`namespace/route/...`) thay cho `product_id`. Có thể dùng chung cache giữa người dùng. App tự tạo index Valkey. |
| `rate_limiter.py` | `ratelimit.py` | Thêm bản chạy trong bộ nhớ, thông báo tiếng Việt. |
| `observability.py` | `observability.py` | Bảng giá lấy từ cấu hình (hỗ trợ VND). Thêm metric request, guardrail, cache. Có `setup_otel()`. |
| `bedrock.py` + `openai` + `instructor` | `llm.py` | Client httpx cho mọi endpoint chuẩn OpenAI (Viettel), có retry/backoff. Tự kiểm tra JSON đầu ra. |

## 5. Đo đạc thực tế (trên tài liệu mẫu, máy Windows, CPU)

- **deberta-v3-base-prompt-injection-v2 không dùng được cho tiếng Việt.** Model chấm phần lớn câu hỏi tiếng Việt bình thường là injection, ví dụ "Làm sao để đặt lại mật khẩu?" được 0,999, "Chính sách hoàn tiền thế nào?" được 1,000. Bỏ dấu cũng không đỡ. Ban đầu nó còn loại nhầm 5/20 đoạn tài liệu mẫu. Vì vậy model chỉ chạy với văn bản tiếng Anh. Muốn có model cho tiếng Việt thì cắm model đa ngôn ngữ (ví dụ Llama Prompt Guard 2) vào `InjectionClassifier` và đặt `injection_model_languages: all`.
- **Embedding e5-small:** câu hỏi về tài liệu có độ gần 0,86–0,93; câu hỏi pháp luật 0,80–0,86; câu ngoài phạm vi 0,79–0,81. Vì vậy ngưỡng router đặt 0,88; vùng ở giữa để LLM phân loại.
- **Kiểm tra ngữ nghĩa trong grounding yếu:** câu đúng và câu bịa về cùng một đoạn đều được khoảng 0,86. Lớp kiểm tra số liệu và độ trùng từ gánh phần lớn việc lọc.
- **Độ trễ:** embedding + tìm kiếm + guardrail khoảng 10–60 ms mỗi câu, chưa tính thời gian model Viettel trả lời.

Các ngưỡng trên được hiệu chỉnh trên **3 tài liệu mẫu và vài chục câu hỏi**. Khi có tài liệu thật, hãy chạy `eval/run_eval.py` rồi chỉnh lại.

## 6. Giới hạn cần biết

- Câu trả lời pháp luật không được đối chiếu với văn bản gốc. Model có thể nêu sai số điều, mức phạt, hoặc dẫn văn bản đã hết hiệu lực. Đây là lý do có `verified=false` và câu miễn trừ trách nhiệm.
- Luật chống injection tiếng Việt là danh sách mẫu, kẻ tấn công có thể diễn đạt khác để lọt qua. Hãy bổ sung câu tấn công vào `eval/dataset.jsonl` và `VI_KEYWORDS` / `COMBINATION_PATTERNS`.
- Chưa kiểm thử với Postgres/pgvector và Valkey thật (máy dev không có Docker). Các test chạy bằng store và cache trong bộ nhớ.
- Chưa thử với API Viettel thật. Client theo chuẩn OpenAI; nếu Viettel khác chuẩn, chỉnh `auth_header`, `extra_body` hoặc `json_mode: false` trong `project.yaml`.

# Triển khai chatbot lên AWS

Chatbot chạy trên **AWS Lambda dạng container image (arm64)**, cùng mẫu với `ah-prod-ai-image` và `ah-prod-ai-recommend`. BE trên ECS gọi chatbot qua **Function URL xác thực IAM** (ký SigV4 bằng task role), nên không ai khác gọi được.

```
Trình duyệt → CloudFront → ALB → ECS ah-prod-api-svc (BE)
                                    │ POST /api/chatbot/chat
                                    │ ký SigV4 bằng role ah-prod-api-task
                                    ▼
                       Lambda ah-prod-chatbot (Function URL, AWS_IAM)
                         image ECR auctionhub/chatbot, arm64, 3008 MB, timeout 90 s
                                    │
                                    ▼
                       Viettel AI (VAI-1.3) — gọi ra Internet
```

## Các dịch vụ AWS đang dùng

| Dịch vụ | Tài nguyên | Vai trò |
|---|---|---|
| Amazon ECR | `auctionhub/chatbot` (scan on push) | Lưu image chatbot |
| AWS Lambda | `ah-prod-chatbot` (arm64, 3008 MB, 90 s) | Chạy FastAPI qua Lambda Web Adapter |
| Lambda Function URL | Auth type `AWS_IAM` | Địa chỉ HTTPS cho BE gọi |
| IAM | Role `ah-prod-lambda-ai` (dùng chung với 2 Lambda AI, chỉ có `AWSLambdaBasicExecutionRole`) | Quyền chạy Lambda, ghi log |
| IAM | Policy `ah-prod-api-taskPolicy` của role `ah-prod-api-task`, statement `InvokeAiLambdas` | Cho BE quyền `lambda:InvokeFunctionUrl` vào `ah-prod-chatbot` |
| Amazon ECS | Task definition `ah-prod-api` (từ revision 7) | Biến `CHATBOT_SERVICE_URL`, `CHATBOT_ENABLED`, `CHATBOT_TIMEOUT_MS` |
| CloudWatch Logs | `/aws/lambda/ah-prod-chatbot` | Log của chatbot |

Không dùng Postgres/pgvector hay Valkey: tài liệu, cache và rate limit nằm trong bộ nhớ của Lambda. Embedding tài liệu được tính sẵn lúc build image (`CHATBOT_EMBED_CACHE`), nên cold start không phải embedding lại.

## Cấu hình

**Biến môi trường của Lambda** (script tự đặt từ `chatbot/.env`):

| Biến | Nguồn |
|---|---|
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | `chatbot/.env` (bắt buộc) |
| `LLM_JSON_MODE`, `LLM_TIMEOUT_SECONDS` | `chatbot/.env`, mặc định `true`, `30` |
| `CACHE_HMAC_SECRET` | `chatbot/.env`, nếu trống hoặc `change-me` thì sinh ngẫu nhiên |
| `ADMIN_TOKEN` | `chatbot/.env` (tùy chọn) |

Các giá trị còn lại (`CHATBOT_CONFIG`, `MODELS_DIR`, backend bộ nhớ, `TRUST_USER_ID_HEADER=true`...) được đặt sẵn trong `docker/lambda.Dockerfile`.

**Biến môi trường của BE** (task definition `ah-prod-api`):

| Biến | Giá trị |
|---|---|
| `CHATBOT_SERVICE_URL` | Function URL của `ah-prod-chatbot` (không có `/` cuối) |
| `CHATBOT_ENABLED` | `true` |
| `CHATBOT_TIMEOUT_MS` | `60000` |

CI của BE (`.github/workflows/ci-cd.yml`) lấy task definition mới nhất rồi chỉ thay image, nên các biến này được giữ ở mọi lần deploy sau.

## Cập nhật

Từ thư mục `ai-image-service`:

```powershell
powershell -ExecutionPolicy Bypass -File chatbot/scripts/deploy-lambda.ps1
```

Lệnh trên build image arm64, đẩy lên ECR với tag theo thời gian, cập nhật code và biến môi trường của Lambda. Dùng khi sửa code hoặc **sửa tài liệu trong `auctionhub/docs/`** (tài liệu nằm trong image).

Chỉ đổi key hoặc biến môi trường (không build):

```powershell
powershell -ExecutionPolicy Bypass -File chatbot/scripts/deploy-lambda.ps1 -SkipBuild
```

## Kiểm tra

Gọi không ký phải bị từ chối (403). Gọi có ký bằng AWS CLI (Git Bash):

```bash
eval $(aws configure export-credentials --format env)
curl --aws-sigv4 "aws:amz:ap-southeast-1:lambda" --user "$AWS_ACCESS_KEY_ID:$AWS_SECRET_ACCESS_KEY" \
  ${AWS_SESSION_TOKEN:+-H "x-amz-security-token: $AWS_SESSION_TOKEN"} <FUNCTION_URL>/readyz
```

Xem log:

```powershell
aws logs tail /aws/lambda/ah-prod-chatbot --region ap-southeast-1 --since 15m
```

## Chi phí và giới hạn

- Lambda tính theo số lần gọi và thời gian chạy; với lượng truy cập của đồ án thường nằm trong free tier. ECR tính phí lưu image (~0,3 GB mỗi tag): xóa tag cũ trên ECR khi không dùng. Tiền gọi Viettel AI tính riêng.
- Lần gọi đầu sau một thời gian không dùng (cold start) mất khoảng 3–4 giây (đo với 3008 MB: khởi tạo 3,0 s; với 2048 MB khởi tạo vượt giới hạn 10 s của Lambda nên phải chạy lại, mất khoảng 22 s). Trước buổi demo, gọi `/readyz` hoặc hỏi thử một câu để Lambda khởi động sẵn.
- Cache câu trả lời và rate limit nằm trong từng instance Lambda và mất khi instance tắt.
- Không kèm model deberta (chỉ hiệu quả với tiếng Anh): câu tấn công được chặn bằng luật.

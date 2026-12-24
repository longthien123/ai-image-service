"""Fake OpenAI-compatible LLM for local development without a Viettel API key.

    python scripts/fake_llm.py            # listens on http://127.0.0.1:9000/v1
    LLM_BASE_URL=http://127.0.0.1:9000/v1 LLM_MODEL=fake ...

Not a language model: it routes by keywords and answers by quoting the first
sentence of the first retrieved chunk, which is enough to exercise every
layer of the pipeline (routing, grounding, citations, cache, telemetry).
"""

from __future__ import annotations

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LEGAL = ("luật", "nghị định", "ly hôn", "khởi kiện", "hợp đồng", "lao động", "thừa kế", "phạt", "thuế")
DOCS = ("tài khoản", "mật khẩu", "hoàn tiền", "đăng ký", "đăng nhập", "website", "điều khoản", "hỗ trợ", "bồi thường",
        "đấu giá", "đặt giá", "đặt cọc", "ví", "nạp tiền", "người bán", "khiếu nại", "thanh toán", "quy chế", "auctionhub")


def reply(messages: list[dict]) -> str:
    system = messages[0]["content"] if messages else ""
    user = messages[-1]["content"] if messages else ""
    if '{"route"' in system:
        q = user.lower()
        route = "docs" if any(k in q for k in DOCS) else "legal" if any(k in q for k in LEGAL) else "out_of_scope"
        return json.dumps({"route": route})
    if "Tài liệu (mỗi đoạn" in user:
        m = re.search(r"^\[([^\]]+)\] \([^)]*\)\n(.+?)(?:\n|$)", user, re.MULTILINE)
        if not m:
            return '{"answer": "", "claims": []}'
        sentence = re.split(r"(?<=[.!?])\s", m.group(2).strip())[0]
        return json.dumps({"answer": sentence, "claims": [{"text": sentence, "sources": [m.group(1)]}]}, ensure_ascii=False)
    return json.dumps({"answer": "Đây là câu trả lời giả lập cho câu hỏi pháp luật (fake LLM).",
                       "references": [], "confidence": "low", "needs_lawyer": True}, ensure_ascii=False)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        text = reply(body.get("messages", []))
        payload = json.dumps({
            "model": body.get("model", "fake"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": sum(len(m.get("content", "")) // 4 for m in body.get("messages", [])),
                      "completion_tokens": len(text) // 4},
        }, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9000
    print(f"fake LLM on http://127.0.0.1:{port}/v1", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()

"""General legal answers from the model's own knowledge (no legal corpus).

There is no source text to verify against, so these answers are returned with
`status=GENERAL_KNOWLEDGE`, `verified=False` and a mandatory disclaimer. The
output guard still runs, and model-proposed references are shown as
"not cross-checked".
"""

from __future__ import annotations

import logging

from .contracts import ChatResponse, LegalDraft, ResponseStatus, Route
from .jsonutil import parse_model
from .llm import LLMClient

logger = logging.getLogger("chatbot_core.legal")

LAWYER_NOTE = "Với trường hợp cụ thể của bạn, nên tham khảo ý kiến luật sư hoặc cơ quan có thẩm quyền."


def answer_legal(llm: LLMClient, system_prompt: str, question: str) -> ChatResponse:
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Câu hỏi: {question}"},
    ]
    result = llm.chat(messages, json_mode=True, step="legal_answer")
    try:
        draft = parse_model(result.text, LegalDraft)
    except Exception:
        # Model ignored the JSON format: keep the text, drop structured references.
        logger.info("legal draft not JSON; using raw text")
        draft = LegalDraft(answer=result.text.strip(), confidence="low")
    if not draft.answer:
        return ChatResponse(status=ResponseStatus.ABSTAINED, route=Route.LEGAL,
                            answer="Mình chưa thể trả lời câu hỏi pháp lý này.", reason="empty legal answer")
    answer = draft.answer.strip()
    if draft.needs_lawyer and LAWYER_NOTE not in answer:
        answer = f"{answer}\n\n{LAWYER_NOTE}"
    return ChatResponse(
        status=ResponseStatus.GENERAL_KNOWLEDGE,
        route=Route.LEGAL,
        answer=answer,
        legal_references=draft.references[:10],
        verified=False,
        reason=f"confidence={draft.confidence}",
    )

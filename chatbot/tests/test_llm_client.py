import json

import httpx
import pytest

from chatbot_core.llm import LLMError, OpenAICompatibleClient


def make_client(handler, **kw):
    client = OpenAICompatibleClient("https://llm.test/v1", "viettel-model", "k", transport=httpx.MockTransport(handler), **kw)
    client.backoff_seconds = 0
    return client


def ok(text="xin chào"):
    return httpx.Response(200, json={"model": "viettel-model", "choices": [{"message": {"content": text}}],
                                     "usage": {"prompt_tokens": 12, "completion_tokens": 3}})


def test_request_shape_and_usage():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return ok()

    r = make_client(handler).chat([{"role": "user", "content": "hi"}], json_mode=True)
    assert r.text == "xin chào" and r.input_tokens == 12 and r.output_tokens == 3
    assert seen["url"] == "https://llm.test/v1/chat/completions"
    assert seen["auth"] == "Bearer k"
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["temperature"] == 0.0


def test_json_mode_can_be_disabled_and_custom_auth_header():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["headers"] = request.headers
        return ok()

    make_client(handler, json_mode_supported=False, auth_header="X-API-Key", auth_prefix="").chat(
        [{"role": "user", "content": "hi"}], json_mode=True)
    assert "response_format" not in seen["body"] and seen["headers"]["x-api-key"] == "k"


def test_retries_on_429_then_succeeds():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(429) if calls["n"] < 2 else ok()

    assert make_client(handler).chat([{"role": "user", "content": "hi"}]).text == "xin chào"
    assert calls["n"] == 2


def test_gives_up_after_retries_and_on_4xx():
    with pytest.raises(LLMError):
        make_client(lambda r: httpx.Response(503), max_retries=1).chat([{"role": "user", "content": "hi"}])
    with pytest.raises(LLMError):
        make_client(lambda r: httpx.Response(401)).chat([{"role": "user", "content": "hi"}])

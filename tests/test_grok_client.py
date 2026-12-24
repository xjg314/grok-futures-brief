import io
import json
import urllib.error

import pytest

from grok_futures_brief import grok_client
from grok_futures_brief.grok_client import (
    GrokError,
    build_dry_run_document,
    build_messages,
    build_request_body,
    call_grok,
    render_markdown_brief,
)
from grok_futures_brief.metrics import build_summary, load_ohlcv_csv


@pytest.fixture
def summary(sample_csv):
    return build_summary(load_ohlcv_csv(sample_csv), "SIM2605")


def test_messages_structure(summary):
    messages = build_messages(summary)
    assert [m["role"] for m in messages] == ["system", "user"]
    assert "SIM2605" in messages[1]["content"]
    assert '"timeframes"' in messages[1]["content"]
    body = build_request_body(summary, model="grok-4")
    assert body["model"] == "grok-4" and body["stream"] is False


def test_markdown_brief(summary):
    md = render_markdown_brief(summary)
    for section in ["# SIM2605 multi-timeframe brief (dry-run)", "## Overview", "## Multi-timeframe structure",
                    "## Volatility and volume", "## Reference levels", "## Caveats"]:
        assert section in md
    for tf in ["| 15m |", "| 1H |", "| 4H |"]:
        assert tf in md
    assert "not trading advice" in md


def test_dry_run_document(summary):
    doc = build_dry_run_document(summary, model="grok-4-fast")
    assert doc["mode"] == "dry-run"
    assert doc["endpoint"] == "https://api.x.ai/v1/chat/completions"
    assert doc["request"]["model"] == "grok-4-fast"
    assert doc["summary"]["symbol"] == "SIM2605"
    json.dumps(doc)


class FakeTransport:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.request = None
        self.timeout = None

    def __call__(self, request, timeout):
        self.request = request
        self.timeout = timeout
        if self.error:
            raise self.error
        return self.response


def test_call_grok_success(summary):
    transport = FakeTransport(json.dumps({"choices": [{"message": {"content": "## Brief"}}]}).encode())
    out = call_grok(summary, model="grok-4", api_key="test-key-not-real", transport=transport)
    assert out == "## Brief"
    req = transport.request
    assert req.full_url == "https://api.x.ai/v1/chat/completions"
    assert req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer test-key-not-real"
    assert req.get_header("Content-type") == "application/json"
    sent = json.loads(req.data.decode())
    assert sent["model"] == "grok-4"
    assert sent["messages"][0]["role"] == "system"


def test_call_grok_reads_key_from_env(summary, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "env-key-not-real")
    transport = FakeTransport(json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode())
    assert call_grok(summary, transport=transport) == "ok"
    assert transport.request.get_header("Authorization") == "Bearer env-key-not-real"


def test_call_grok_missing_key(summary, monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    with pytest.raises(GrokError, match="XAI_API_KEY is not set"):
        call_grok(summary, transport=FakeTransport(b"{}"))


def test_call_grok_http_error(summary):
    err = urllib.error.HTTPError("https://api.x.ai", 401, "Unauthorized", {}, io.BytesIO(b""))
    with pytest.raises(GrokError, match="HTTP 401"):
        call_grok(summary, api_key="k", transport=FakeTransport(error=err))


def test_call_grok_network_error(summary):
    with pytest.raises(GrokError, match="could not reach"):
        call_grok(summary, api_key="k", transport=FakeTransport(error=urllib.error.URLError("down")))


@pytest.mark.parametrize("raw", [b"not json", b"{}", b'{"choices": []}', b'{"choices": [{"message": {"content": 5}}]}'])
def test_call_grok_bad_response(summary, raw):
    with pytest.raises(GrokError, match="unexpected response"):
        call_grok(summary, api_key="k", transport=FakeTransport(raw))


def test_default_transport_is_used(summary, monkeypatch):
    seen = {}

    def fake_default(request, timeout):
        seen["url"] = request.full_url
        return json.dumps({"choices": [{"message": {"content": "via default"}}]}).encode()

    monkeypatch.setattr(grok_client, "_default_transport", fake_default)
    assert call_grok(summary, api_key="k") == "via default"
    assert seen["url"].endswith("/chat/completions")

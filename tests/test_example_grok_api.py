"""Tests for examples/grok-api/grok_handover.py. No network: the transport is mocked."""
import importlib.util
import json
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "grok-api" / "grok_handover.py"


@pytest.fixture()
def mod():
    spec = importlib.util.spec_from_file_location("grok_handover_example", EXAMPLE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _reply(content: str) -> bytes:
    return json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}]}).encode()


class FakeTransport:
    def __init__(self, content: str):
        self.content = content
        self.calls = []

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, json.loads(body)))
        return _reply(self.content)


GOOD = json.dumps({"session_note": "fixed parser", "current_state": "tests green; next: release"})


def test_request_goes_to_xai_openai_compatible_endpoint(mod, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "test-key")
    monkeypatch.delenv("XAI_BASE_URL", raising=False)
    monkeypatch.delenv("XAI_MODEL", raising=False)
    t = FakeTransport(GOOD)
    assert mod.summarize_with_grok("log", transport=t) == ("fixed parser", "tests green; next: release")
    url, headers, payload = t.calls[0]
    assert url == "https://api.x.ai/v1/chat/completions"
    assert headers["Authorization"] == "Bearer test-key"
    assert payload["model"] == "grok-4"
    assert payload["messages"][0]["role"] == "system"
    assert payload["messages"][1]["content"] == "log"


def test_model_and_base_url_overridable_by_env(mod, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "k")
    monkeypatch.setenv("XAI_MODEL", "grok-custom")
    monkeypatch.setenv("XAI_BASE_URL", "https://us-east-1.api.x.ai/v1/")
    t = FakeTransport(GOOD)
    mod.summarize_with_grok("log", transport=t)
    assert t.calls[0][0] == "https://us-east-1.api.x.ai/v1/chat/completions"
    assert t.calls[0][2]["model"] == "grok-custom"


def test_missing_key_fails_before_any_request(mod, monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    t = FakeTransport(GOOD)
    with pytest.raises(RuntimeError, match="XAI_API_KEY"):
        mod.summarize_with_grok("log", transport=t)
    assert t.calls == []


def test_transcript_is_tail_trimmed(mod):
    long = "x" * (mod.MAX_TRANSCRIPT_CHARS + 50) + "END"
    payload = mod.build_request(long)
    sent = payload["messages"][1]["content"]
    assert len(sent) == mod.MAX_TRANSCRIPT_CHARS
    assert sent.endswith("END")


def test_parse_reply_accepts_fenced_json(mod):
    assert mod.parse_reply(_reply("```json\n" + GOOD + "\n```")) == ("fixed parser", "tests green; next: release")


def test_parse_reply_rejects_incomplete_summary(mod):
    with pytest.raises(ValueError):
        mod.parse_reply(_reply(json.dumps({"session_note": "only half"})))


def test_run_handover_writes_memory_locally(mod, monkeypatch, tmp_path):
    monkeypatch.setenv("XAI_API_KEY", "k")
    mem = tmp_path / "memory"
    executed = mod.run_handover(
        "session transcript",
        memory_dir=mem,
        checkpoint=tmp_path / "cp.json",
        push=False,
        transport=FakeTransport(GOOD),
    )
    assert executed == ["session_note", "current_state", "publish"]
    text = "\n".join(p.read_text(encoding="utf-8") for p in mem.rglob("*.md"))
    assert "fixed parser" in text
    assert "next: release" in text


def test_main_requires_an_argument(mod, capsys):
    assert mod.main([]) == 2
    assert "usage" in capsys.readouterr().err


def test_transport_refuses_redirects(mod):
    import urllib.error
    import urllib.request

    handler = mod._NoRedirect()
    req = urllib.request.Request("https://api.x.ai/v1/chat/completions", headers={"Authorization": "Bearer k"})
    with pytest.raises(urllib.error.HTTPError, match="refusing redirect"):
        handler.redirect_request(req, None, 302, "Found", {}, "https://evil.test/")


def test_transport_rejects_plain_http(mod):
    with pytest.raises(ValueError, match="https"):
        mod._urllib_transport("http://api.x.ai/v1/chat/completions", {}, b"{}")


@pytest.mark.parametrize(
    "base",
    ["https://example.test/v1", "http://api.x.ai/v1", "https://api.x.ai.evil.test/v1", "https://evilx.ai/v1"],
)
def test_key_is_never_sent_to_a_non_xai_host(mod, monkeypatch, base):
    monkeypatch.setenv("XAI_API_KEY", "k")
    monkeypatch.setenv("XAI_BASE_URL", base)
    t = FakeTransport(GOOD)
    with pytest.raises(ValueError, match="x.ai"):
        mod.summarize_with_grok("log", transport=t)
    assert t.calls == []


def test_key_is_redacted_from_prompt_and_from_memory(mod, monkeypatch, tmp_path):
    fake = "synthetic" + "-dummy-" + "value" * 3  # not a real credential
    monkeypatch.setenv("XAI_API_KEY", fake)
    monkeypatch.delenv("XAI_BASE_URL", raising=False)
    echo = json.dumps({"session_note": "used " + fake, "current_state": "configured " + fake})
    t = FakeTransport(echo)
    mem = tmp_path / "memory"
    mod.run_handover("env var is " + fake, memory_dir=mem, checkpoint=tmp_path / "cp.json", transport=t)
    assert fake not in json.dumps(t.calls[0][2])
    text = "\n".join(p.read_text(encoding="utf-8") for p in mem.rglob("*") if p.is_file())
    assert fake not in text
    assert "[redacted]" in text

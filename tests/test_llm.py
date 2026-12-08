from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from cmc import llm


class Out(BaseModel):
    revenue: float | None
    year: int


def fake_resp(parsed, stop="end_turn"):
    return SimpleNamespace(
        parsed_output=parsed, stop_reason=stop, model="claude-sonnet-5-5",
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0),
    )


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def parse(self, **kwargs):
        self.requests.append(kwargs)
        return self.responses.pop(0)


@pytest.fixture
def fake(monkeypatch):
    def install(responses):
        msgs = FakeMessages(responses)
        monkeypatch.setattr(llm, "_client", SimpleNamespace(messages=msgs))
        llm.reset_usage()
        return msgs
    return install


def test_cost_sonnet():
    # 1M in * $2 + 1M out * $10
    assert llm.cost_usd("claude-sonnet-5-5", 1_000_000, 1_000_000) == pytest.approx(12.0)


def test_structured_ok_and_pdf_block(fake):
    msgs = fake([fake_resp(Out(revenue=1.5, year=2024))])
    out = llm.call_structured("extract", Out, pdf_bytes=b"%PDF-1.4", label="t")
    assert out == {"revenue": 1.5, "year": 2024}
    content = msgs.requests[0]["messages"][0]["content"]
    assert content[0]["type"] == "document" and content[0]["source"]["media_type"] == "application/pdf"
    assert content[1] == {"type": "text", "text": "extract"}
    assert llm.usage.summary()["total_cost_usd"] == pytest.approx(0.004)


def test_structured_retries_once_with_error(fake):
    msgs = fake([fake_resp({"revenue": "abc", "year": 2024}), fake_resp({"revenue": None, "year": 2024})])
    out = llm.call_structured("extract", Out)
    assert out == {"revenue": None, "year": 2024}
    assert len(msgs.requests) == 2
    assert "neprošla validací" in msgs.requests[1]["messages"][0]["content"][-1]["text"]


def test_structured_gives_up_after_two(fake):
    fake([fake_resp({"year": "x"}), fake_resp({"year": "y"})])
    with pytest.raises(llm.LLMError):
        llm.call_structured("extract", Out)


def test_refusal_raises(fake):
    fake([fake_resp(None, stop="refusal")])
    with pytest.raises(llm.LLMError):
        llm.call_structured("extract", Out)


def test_cost_openrouter_slug():
    assert llm.cost_usd("anthropic/claude-sonnet-5.5", 1_000_000, 0) == pytest.approx(2.0)


def test_provider_default_models(monkeypatch):
    from cmc import config
    monkeypatch.delenv("CMC_MODEL", raising=False)
    monkeypatch.setenv("CMC_PROVIDER", "openrouter")
    assert config.model_name() == "anthropic/claude-sonnet-5.5"
    monkeypatch.setenv("CMC_PROVIDER", "anthropic")
    assert config.model_name() == "claude-sonnet-5-5"

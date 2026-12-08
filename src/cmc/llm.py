"""Thin wrapper around the Anthropic API.

Structured output: the plan suggested forced tool use (tool_choice={"type": "tool"}), but on
claude-sonnet-5-5 forced tool_choice returns HTTP 400. We therefore use the API's structured
outputs (`client.messages.parse(output_format=PydanticModel)`), which constrains the response to
the model's JSON Schema. The result is validated by Pydantic; on failure we retry once with the
error message appended to the prompt.

Every call is recorded (tokens, cost in USD) so the pipeline can write it to run_meta.json.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from cmc import config

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_client: anthropic.Anthropic | None = None


class LLMError(RuntimeError):
    pass


def client() -> anthropic.Anthropic:
    """Anthropic SDK client, pointed either at Anthropic or at OpenRouter's Messages endpoint."""
    global _client
    if config.demo_mode():
        raise LLMError("Demo režim (CMC_DEMO): volání AI je vypnuté")
    if _client is None:
        # SDK retries 408/409/429/5xx and connection errors; 3 attempts total like the rest.
        if config.provider() == "openrouter":
            key = os.getenv("OPENROUTER_API_KEY", "").strip()
            if not key:
                raise LLMError("Chybí OPENROUTER_API_KEY v .env")
            # OpenRouter expects "Authorization: Bearer <key>" -> auth_token, not api_key
            _client = anthropic.Anthropic(base_url=config.OPENROUTER_BASE_URL, auth_token=key,
                                          api_key=None, max_retries=2, timeout=600.0)
        else:
            _client = anthropic.Anthropic(max_retries=2, timeout=600.0)
    return _client


def _price_key(model: str) -> str:
    """'anthropic/claude-sonnet-5.5' (OpenRouter) -> 'claude-sonnet-5-5'."""
    return model.split("/", 1)[-1].replace(".", "-")


# --- Usage / cost tracking -------------------------------------------------------------------


@dataclass
class CallRecord:
    label: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: float
    seconds: float
    attempt: int


@dataclass
class UsageLog:
    calls: list[CallRecord] = field(default_factory=list)
    prompts: dict[str, str] = field(default_factory=dict)  # prompt name -> sha256[:12]

    def summary(self) -> dict[str, Any]:
        return {
            "provider": config.provider(),
            "model": config.model_name(),
            "prompt_versions": dict(self.prompts),
            "calls": [asdict(c) for c in self.calls],
            "total_input_tokens": sum(c.input_tokens for c in self.calls),
            "total_output_tokens": sum(c.output_tokens for c in self.calls),
            "total_cost_usd": round(sum(c.cost_usd for c in self.calls), 4),
        }


usage = UsageLog()


def reset_usage() -> None:
    usage.calls.clear()
    usage.prompts.clear()


def cost_usd(model: str, input_tokens: int, output_tokens: int, cache_read_tokens: int = 0) -> float:
    prices = config.rules()["llm"]["pricing_usd_per_mtok"].get(_price_key(model))
    if prices is None:
        log.warning("No pricing for model %s; cost recorded as 0", model)
        return 0.0
    return (
        input_tokens * prices["input"]
        + output_tokens * prices["output"]
        + cache_read_tokens * prices.get("cache_read", prices["input"])
    ) / 1_000_000


def _record(label: str, resp: Any, started: float, attempt: int) -> None:
    u = resp.usage
    cache_read = getattr(u, "cache_read_input_tokens", 0) or 0
    rec = CallRecord(
        label=label,
        model=resp.model,
        input_tokens=u.input_tokens,
        output_tokens=u.output_tokens,
        cache_read_tokens=cache_read,
        cost_usd=cost_usd(resp.model, u.input_tokens, u.output_tokens, cache_read),
        seconds=round(time.monotonic() - started, 2),
        attempt=attempt,
    )
    usage.calls.append(rec)
    log.info("LLM %s: %d in / %d out tokens, $%.4f", label, rec.input_tokens, rec.output_tokens, rec.cost_usd)


# --- Prompts ---------------------------------------------------------------------------------


def load_prompt(name: str) -> str:
    """Load prompts/{name}.md and record its version (content hash) for run_meta.json."""
    path = config.PROMPTS_DIR / f"{name}.md"
    text = path.read_text(encoding="utf-8")
    usage.prompts[name] = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return text


# --- Calls -----------------------------------------------------------------------------------


def _content(prompt: str, pdf_bytes: bytes | None) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    if pdf_bytes is not None:
        blocks.append({
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.standard_b64encode(pdf_bytes).decode("ascii"),
            },
        })
    blocks.append({"type": "text", "text": prompt})
    return blocks


def _check_stop(resp: Any, label: str) -> None:
    if resp.stop_reason == "refusal":
        details = getattr(resp, "stop_details", None)
        raise LLMError(f"Model odmítl požadavek ({label}): {getattr(details, 'category', None)}")
    if resp.stop_reason == "max_tokens":
        raise LLMError(f"Odpověď useknuta limitem max_tokens ({label})")


def call_structured(prompt: str, schema: type[T], pdf_bytes: bytes | None = None, *,
                    label: str = "structured", system: str | None = None) -> dict[str, Any]:
    """Return a dict validated against `schema`. One retry with the validation error."""
    max_tokens = config.rules()["llm"]["max_tokens"]
    error: str | None = None
    for attempt in (1, 2):
        text = prompt if error is None else (
            f"{prompt}\n\nPředchozí odpověď neprošla validací schématu:\n{error}\n"
            "Oprav ji a vrať znovu celý výstup podle schématu."
        )
        started = time.monotonic()
        kwargs: dict[str, Any] = {}
        if system:
            kwargs["system"] = system
        try:
            resp = client().messages.parse(
                model=config.model_name(),
                max_tokens=max_tokens,
                messages=[{"role": "user", "content": _content(text, pdf_bytes)}],
                output_format=schema,
                **kwargs,
            )
        except (ValidationError, json.JSONDecodeError) as exc:
            error = str(exc)[:2000]
            log.warning("Structured output invalid (%s, attempt %d): %s", label, attempt, error)
            continue
        _record(label, resp, started, attempt)
        _check_stop(resp, label)
        parsed = resp.parsed_output
        try:
            obj = parsed if isinstance(parsed, schema) else schema.model_validate(parsed)
            return obj.model_dump(mode="json")
        except ValidationError as exc:
            error = str(exc)[:2000]
            log.warning("Structured output invalid (%s, attempt %d): %s", label, attempt, error)
    raise LLMError(f"Výstup modelu neprošel validací ani po opakování ({label}): {error}")


def call_text(prompt: str, *, label: str = "text", system: str | None = None) -> str:
    started = time.monotonic()
    kwargs: dict[str, Any] = {}
    if system:
        kwargs["system"] = system
    resp = client().messages.create(
        model=config.model_name(),
        max_tokens=config.rules()["llm"]["max_tokens"],
        messages=[{"role": "user", "content": prompt}],
        **kwargs,
    )
    _record(label, resp, started, 1)
    _check_stop(resp, label)
    return "".join(b.text for b in resp.content if b.type == "text")


def write_run_meta(path: Path, extra: dict[str, Any] | None = None) -> None:
    meta = usage.summary() | (extra or {})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

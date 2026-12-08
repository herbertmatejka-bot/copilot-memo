"""Project configuration: .env + config/rules.yaml."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = ROOT / "data" / "cache"
RUNS_DIR = ROOT / "runs"
PROMPTS_DIR = ROOT / "prompts"
RULES_PATH = ROOT / "config" / "rules.yaml"
DEMO_DIR = ROOT / "data" / "demo"

load_dotenv(ROOT / ".env")

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openrouter": "anthropic/claude-sonnet-5.5",
}
OPENROUTER_BASE_URL = "https://openrouter.ai/api"


def provider() -> str:
    """LLM provider: "openrouter" (Anthropic-compatible Messages endpoint) or "anthropic"."""
    p = (os.getenv("CMC_PROVIDER") or "anthropic").strip().lower()
    if p not in DEFAULT_MODELS:
        raise ValueError(f"Neznámý CMC_PROVIDER={p!r}; použijte 'openrouter' nebo 'anthropic'")
    return p


def demo_mode() -> bool:
    """CMC_DEMO=1: read-only public demo. Only stored snapshots, no LLM calls, no network."""
    return os.getenv("CMC_DEMO", "").strip().lower() in ("1", "true", "yes")


def model_name() -> str:
    return (os.getenv("CMC_MODEL") or "").strip() or DEFAULT_MODELS[provider()]


def contact() -> str:
    """Contact for the User-Agent. Empty unless the user sets CMC_CONTACT."""
    return os.getenv("CMC_CONTACT", "").strip()


def user_agent() -> str:
    base = "CreditMemoCopilot/0.1 (school project, VSE Praha"
    c = contact()
    return f"{base}; {c})" if c else f"{base})"


@lru_cache(maxsize=1)
def rules() -> dict[str, Any]:
    with open(RULES_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def company_cache_dir(ico: str) -> Path:
    d = CACHE_DIR / ico
    d.mkdir(parents=True, exist_ok=True)
    return d

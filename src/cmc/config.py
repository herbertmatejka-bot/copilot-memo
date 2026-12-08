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

load_dotenv(ROOT / ".env")

DEFAULT_MODEL = "claude-sonnet-5-5"


def model_name() -> str:
    return os.getenv("CMC_MODEL") or DEFAULT_MODEL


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

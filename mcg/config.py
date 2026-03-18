"""Runtime configuration and defaults."""

import os
from pathlib import Path

# ── Database ──────────────────────────────────────────────────────────────────
DEFAULT_DB_PATH: Path = Path.home() / ".mcg" / "mcg.db"

# ── LLM Provider ──────────────────────────────────────────────────────────────
# Set MCG_LLM_PROVIDER=openai to use OpenAI-compatible endpoint
# (covers Copilot proxy at http://127.0.0.1:8069/v1 with api_key=dummy-key)
LLM_PROVIDER: str = os.getenv("MCG_LLM_PROVIDER", "anthropic")   # "anthropic" | "openai"
MODEL: str = os.getenv("MCG_MODEL", "claude-sonnet-4-6")
# OpenAI-compatible (Copilot proxy, Azure, local Ollama, etc.)
OPENAI_BASE_URL: str = os.getenv("MCG_BASE_URL", "http://127.0.0.1:8069/v1")
OPENAI_API_KEY: str = os.getenv("MCG_API_KEY", "dummy-key")

# ── Chunking ──────────────────────────────────────────────────────────────────
CHUNK_SIZE: int = int(os.getenv("MCG_CHUNK_SIZE", "1500"))
CHUNK_OVERLAP: int = int(os.getenv("MCG_CHUNK_OVERLAP", "200"))
DOC_SAMPLE_SIZE: int = 3000   # chars sent to DocumentAgent for classification

# ── Quality signals ───────────────────────────────────────────────────────────
AUTO_ACCEPT_THRESHOLD: float = 0.65     # below this → flag for human review
PATTERN_PROMOTE_THRESHOLD: float = 0.75 # success_rate needed to auto-promote trace → Pattern
MAX_RETRIES: int = 2                    # LLM JSON parse retry attempts

# ── Context layers ────────────────────────────────────────────────────────────
LAYER_UNIVERSAL = 1
LAYER_INDUSTRY = 2
LAYER_ORG = 3
LAYER_PROJECT = 4

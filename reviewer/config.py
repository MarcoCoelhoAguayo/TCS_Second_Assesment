"""Shared paths and agent settings, following the course's configuration pattern.

Importing this module makes no API calls and does not load credentials. The key
is read only when the UI checks its availability or a live review starts.
"""
import os
from pathlib import Path

from dotenv import dotenv_values

# Locations. Data stays shared with the assessment and its offline tests.
APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent

# Model and bounds. No implicit SDK default, so a review is reproducible.
MODEL = "claude-haiku-4-5-20251001"
MAX_TURNS = 18
MAX_BUDGET_USD = 0.75
TIMEOUT_SECONDS = 240

# Tool availability is configured separately from permission to execute a tool.
TOOL_NAMES = ["policy", "employee", "history", "evaluate", "save_decision", "update_from_followup"]
ALLOWED = ["mcp__inbox__read_claim"] + ["mcp__review__" + name for name in TOOL_NAMES]


def api_key(root: Path = ROOT) -> str:
    """Read the local key without putting it into global process state or logs."""
    return dotenv_values(root / ".env").get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")

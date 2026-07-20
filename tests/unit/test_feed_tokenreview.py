"""Tests for .github/actions/pr-context/feed_tokenreview.py.

Only the pure payload-building functions are exercised here — the network
call (`run`/`_post_json`) is an integration boundary tested manually per
the roadmap's Phase 4 verification steps, not with mocked HTTP in CI.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT_PATH = (
    Path(__file__).resolve().parents[2]
    / ".github"
    / "actions"
    / "pr-context"
    / "feed_tokenreview.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("feed_tokenreview", _SCRIPT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_build_turns_payload_single_user_turn():
    mod = _load()
    turns = mod.build_turns_payload("# Code Context\nsome content")
    assert len(turns) == 1
    assert turns[0]["role"] == "user"
    assert turns[0]["content"] == "# Code Context\nsome content"
    assert "T" in turns[0]["timestamp"]  # ISO 8601


def test_build_history_payload_maps_analysis_fields():
    mod = _load()
    analysis = {
        "summary": "PR touched 3 files",
        "debtScore": 12.5,
        "efficiencyScore": 87.5,
        "redundantContextEstimate": 5.0,
        "originalPromptSelected": "original text",
        "optimizedPromptSelected": "optimized text",
    }
    turns = [{"role": "user", "content": "x", "timestamp": "2026-01-01T00:00:00Z"}]
    payload = mod.build_history_payload(
        analysis, turns, file_name="pr-42-context.md", walk_session_id="uuid-123"
    )
    assert payload["fileName"] == "pr-42-context.md"
    assert payload["promptDebt"] == 12.5
    assert payload["tokenEfficiency"] == 87.5
    assert payload["redundantContext"] == 5.0
    assert payload["originalPromptSample"] == "original text"
    assert payload["optimizedPromptSample"] == "optimized text"
    assert payload["turnsCount"] == 1
    assert payload["turns"] == turns
    assert payload["source"] == "pr-context"
    assert payload["walkSessionId"] == "uuid-123"
    assert payload["schema_version"] == "1"


def test_build_history_payload_defaults_missing_analysis_fields():
    mod = _load()
    payload = mod.build_history_payload({}, [], file_name="x.md", walk_session_id=None)
    assert payload["promptDebt"] == 0
    assert payload["summary"] == ""
    assert payload["walkSessionId"] is None


def test_run_skips_on_empty_context(capsys):
    mod = _load()
    ok = mod.run("http://localhost:3000", "token", "   ", "x.md", None)
    assert ok is False

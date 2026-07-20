"""Tests for .github/actions/pr-context/merge_walk_report.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT_PATH = (
    Path(__file__).resolve().parents[2]
    / ".github"
    / "actions"
    / "pr-context"
    / "merge_walk_report.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("merge_walk_report", _SCRIPT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_merge_keeps_analyze_fields():
    mod = _load()
    analyze = {"session_id": "abc", "token_count": 500, "total_cost_usd": 0.002, "warnings": []}
    scrub = {"has_secrets": False, "findings": []}
    merged = mod.merge(scrub, analyze)
    assert merged["session_id"] == "abc"
    assert merged["token_count"] == 500
    assert merged["total_cost_usd"] == 0.002


def test_merge_overrides_has_secrets_from_scrub_not_analyze():
    mod = _load()
    # analyze ran on already-scrubbed text, so its own has_secrets is False —
    # scrub's original finding must still win.
    analyze = {"token_count": 100, "has_secrets": False}
    scrub = {"has_secrets": True, "findings": [{"type": "AWS_KEY"}, {"type": "EMAIL"}]}
    merged = mod.merge(scrub, analyze)
    assert merged["has_secrets"] is True
    assert merged["secret_findings_count"] == 2


def test_merge_handles_missing_findings_list():
    mod = _load()
    merged = mod.merge({"has_secrets": False}, {"token_count": 10})
    assert merged["secret_findings_count"] == 0


def test_merge_carries_clean_context_for_safe_rendering():
    mod = _load()
    scrub = {"has_secrets": True, "findings": [{}], "clean": "safe [REDACTED] text"}
    merged = mod.merge(scrub, {"token_count": 10})
    assert merged["clean_context"] == "safe [REDACTED] text"

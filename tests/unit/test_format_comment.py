"""Tests for the PR-comment formatter (.github/actions/pr-context/format_comment.py).

The formatter lives outside the package so the action can run it as a plain
script. We import it via a small spec-based loader to keep the tests in
the standard pytest tree.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

_FORMATTER_PATH = (
    Path(__file__).resolve().parents[2]
    / ".github" / "actions" / "pr-context" / "format_comment.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("format_comment", _FORMATTER_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _bundle(**overrides) -> dict:
    base = {
        "context_text": "# Code Context\n## Function: a.b.c\n",
        "estimated_tokens": 500,
        "budget_tokens": 4000,
        "baseline_tokens": 5000,
        "tokens_saved": 4500,
        "seeds": [
            {"fqn": "pkg.mod.func", "node_type": "Function"},
            {"fqn": "pkg.mod.MyClass.method", "node_type": "Method"},
        ],
        "dropped_count": 0,
        "notes": [],
        "nodes": [
            {
                "node_id": "n1",
                "fqn": "pkg.mod.func",
                "node_type": "Function",
                "file_path": "pkg/mod.py",
                "start_line": 10,
                "end_line": 20,
                "score": 1.2,
                "reason": "touched",
                "distance": 0,
            }
        ],
    }
    base.update(overrides)
    return base


def test_render_includes_savings_headline():
    fmt = _load()
    out = fmt._render(_bundle())
    assert "Saved ~4,500 tokens (90%)" in out
    assert "files in full: 5,000" in out


def test_render_omits_savings_when_baseline_zero():
    fmt = _load()
    out = fmt._render(_bundle(baseline_tokens=0, tokens_saved=0))
    assert "Saved ~" not in out


def test_render_splits_file_seeds_from_symbol_seeds():
    fmt = _load()
    bundle = _bundle(seeds=[
        {"fqn": "pkg.mod.func", "node_type": "Function"},
        {"fqn": ".github/workflows/ci.yml", "node_type": "ConfigFile"},
        {"fqn": "src/static.txt", "node_type": "File"},
    ])
    out = fmt._render(bundle)
    assert "**Touched symbols**" in out
    assert "**Changed files**" in out
    # ConfigFile shouldn't be in the "Touched symbols" group.
    touched_block = out.split("**Touched symbols**", 1)[1].split("\n\n", 1)[0]
    assert ".github/workflows/ci.yml" not in touched_block
    assert "src/static.txt" not in touched_block
    # And conversely, the symbol shouldn't sneak into "Changed files".
    changed_block = out.split("**Changed files**", 1)[1].split("\n\n", 1)[0]
    assert "pkg.mod.func" not in changed_block


def test_render_accepts_legacy_string_seeds():
    # The M2 bundle shape: seeds is a list of bare FQN strings.
    fmt = _load()
    bundle = _bundle(seeds=["pkg.mod.func", "pkg.mod.other"])
    out = fmt._render(bundle)
    assert "pkg.mod.func" in out
    assert "pkg.mod.other" in out
    # Unknown node_type → treated as a symbol seed, not filtered out.
    assert "**Touched symbols**" in out


def test_render_marker_present_and_is_first_line():
    fmt = _load()
    out = fmt._render(_bundle())
    assert out.splitlines()[0] == fmt.MARKER


def test_render_omits_walk_line_when_no_report():
    fmt = _load()
    out = fmt._render(_bundle())
    assert "walk-verified" not in out


def test_render_includes_walk_verified_tokens_and_cost():
    fmt = _load()
    walk = {
        "session_id": "abc-123",
        "token_count": 612,
        "total_cost_usd": 0.00183,
        "has_secrets": False,
        "warnings": [],
    }
    out = fmt._render(_bundle(), walk)
    assert "**walk-verified:** 612 tokens" in out
    assert "$0.0018" in out


def test_render_flags_secrets_from_walk_report():
    fmt = _load()
    walk = {
        "token_count": 100,
        "has_secrets": True,
        "secret_findings_count": 2,
        "warnings": [{"Code": "SECRET"}],
    }
    out = fmt._render(_bundle(), walk)
    assert "2 secret(s) found and redacted" in out
    assert "walk scrub" in out


def test_render_shows_warning_count_without_secrets():
    fmt = _load()
    walk = {"token_count": 100, "has_secrets": False, "warnings": [{"Code": "LONG_LINE"}]}
    out = fmt._render(_bundle(), walk)
    assert "1 warning(s)" in out


def test_render_uses_walk_scrubbed_text_not_raw_context():
    fmt = _load()
    bundle = _bundle(context_text="AWS key: AKIAIOSFODNN7EXAMPLE\nsafe line")
    walk = {
        "token_count": 10,
        "has_secrets": True,
        "secret_findings_count": 1,
        "clean_context": "AWS key: [REDACTED:AWS_KEY]\nsafe line",
    }
    out = fmt._render(bundle, walk)
    assert "AKIAIOSFODNN7EXAMPLE" not in out
    assert "[REDACTED:AWS_KEY]" in out


def test_render_falls_back_to_raw_context_when_walk_absent():
    fmt = _load()
    bundle = _bundle(context_text="plain text, no walk run")
    out = fmt._render(bundle)
    assert "plain text, no walk run" in out


def test_render_ignores_malformed_walk_report():
    fmt = _load()
    # Missing token_count entirely — treated as "nothing to show".
    out = fmt._render(_bundle(), {"has_secrets": True})
    assert "walk-verified" not in out


def test_main_reads_optional_walk_report_arg(tmp_path):
    fmt = _load()
    bundle_path = tmp_path / "bundle.json"
    bundle_path.write_text(json.dumps(_bundle()))
    walk_path = tmp_path / "walk.json"
    walk_path.write_text(json.dumps({"token_count": 42, "has_secrets": False}))

    report = fmt._read_walk_report(["format_comment.py", str(bundle_path), str(walk_path)])
    assert report == {"token_count": 42, "has_secrets": False}


def test_main_walk_report_arg_missing_is_none():
    fmt = _load()
    assert fmt._read_walk_report(["format_comment.py", "bundle.json"]) is None


def test_main_walk_report_unreadable_path_is_none():
    fmt = _load()
    assert fmt._read_walk_report(["format_comment.py", "bundle.json", "/nonexistent/walk.json"]) is None

"""Render a KnowStack PR-context bundle JSON into a PR comment body.

Used by `.github/workflows/pr-context.yml`. Reads the JSON bundle from a path
(or stdin), prints markdown to stdout. Kept out of the workflow YAML so the
string handling and counts stay testable.

The output always starts with the marker `<!-- knowstack-pr-context -->`,
which the workflow uses to find and update an existing comment instead of
appending a new one on every push.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

MARKER = "<!-- knowstack-pr-context -->"

# Display order for the breakdown table. Matches REASON_WEIGHT in
# knowstack/pr_context/budget.py so the comment mirrors selection priority.
REASON_ORDER = ("touched", "test", "caller", "callee", "impacted", "related_config")
REASON_LABEL = {
    "touched": "Touched (the diff itself)",
    "test": "Tests",
    "caller": "Direct callers",
    "callee": "Direct callees",
    "impacted": "Transitively impacted",
    "related_config": "Related configs",
}

# Node types that represent code symbols a reviewer can reason about.
# Anything else (a bare File node, a ConfigFile when a YAML/TOML was edited
# but no symbol covers the hunk) is shown under "Changed files" rather than
# pretending to be a touched symbol.
SYMBOL_TYPES = {
    "Function", "Method", "Class", "Test",
    "ApiEndpoint", "DbModel", "Interface", "TypeAlias",
}


def main(argv: list[str]) -> int:
    raw = _read_input(argv)
    try:
        bundle = json.loads(raw)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"format_comment: invalid JSON ({exc})\n")
        print(_empty_comment("Could not parse the context bundle (invalid JSON)."))
        return 0  # advisory action — never fail CI

    if bundle.get("empty"):
        print(_empty_comment("No file changes detected in this PR's diff."))
        return 0

    walk_report = _read_walk_report(argv)

    print(_render(bundle, walk_report))
    return 0


def _read_walk_report(argv: list[str]) -> dict | None:
    """Load the optional second CLI arg: `walk analyze --json` output.

    Best-effort — a missing, unreadable, or malformed walk report never
    fails the comment; it just means the walk-verified line is omitted.
    """
    if len(argv) <= 2:
        return None
    try:
        raw = Path(argv[2]).read_text(encoding="utf-8")
        report = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"format_comment: ignoring unreadable walk report ({exc})\n")
        return None
    return report if isinstance(report, dict) else None


# ── rendering ───────────────────────────────────────────────────────────────


def _render(bundle: dict, walk: dict | None = None) -> str:
    used = int(bundle.get("estimated_tokens", 0))
    budget = int(bundle.get("budget_tokens", 0))
    baseline = int(bundle.get("baseline_tokens", 0))
    saved = int(bundle.get("tokens_saved", 0))
    nodes = bundle.get("nodes", []) or []
    dropped = int(bundle.get("dropped_count", 0))
    notes = bundle.get("notes", []) or []
    seeds_raw = bundle.get("seeds", []) or []
    context_text = bundle.get("context_text", "") or ""
    if walk and "clean_context" in walk:
        # Always prefer walk's scrubbed text once walk ran — it's a no-op
        # when nothing was found, and the only thing standing between a
        # redacted secret and it being posted verbatim in this comment
        # when something was.
        context_text = walk["clean_context"] or context_text

    # Accept both the M3+ shape (list of {fqn, node_type}) and the M2 shape
    # (list of bare FQN strings) so the action can render an older bundle
    # during a partial upgrade.
    symbol_seeds: list[str] = []
    file_seeds: list[str] = []
    for entry in seeds_raw:
        if isinstance(entry, dict):
            fqn = str(entry.get("fqn", ""))
            nt = str(entry.get("node_type", ""))
        else:
            fqn = str(entry)
            nt = ""
        if not fqn:
            continue
        if nt and nt not in SYMBOL_TYPES:
            file_seeds.append(fqn)
        else:
            symbol_seeds.append(fqn)

    # Sort for stable rendering across runs (matters for the upsert check —
    # comment bodies should be deterministic for the same bundle).
    nodes = sorted(
        nodes,
        key=lambda n: (
            REASON_ORDER.index(n.get("reason", "related_config"))
            if n.get("reason") in REASON_ORDER else 99,
            int(n.get("distance", 0)),
            str(n.get("fqn", "")),
        ),
    )

    breakdown = Counter(n.get("reason", "?") for n in nodes)
    touched = [n for n in nodes if n.get("reason") == "touched"]

    parts: list[str] = [MARKER, "### KnowStack PR review context", ""]

    # Lead with the savings line — that's the demo punchline. Only show it
    # when we have a non-trivial baseline (skip if files were missing or
    # all-deleted, where the comparison would be misleading).
    if baseline > 0 and used > 0:
        pct_saved = 100 * saved / baseline if baseline else 0
        parts.append(
            f"**Saved ~{saved:,} tokens ({pct_saved:.0f}%)** vs. pasting the "
            f"full changed files into your reviewer "
            f"(this bundle: {used:,} tokens, files in full: {baseline:,})."
        )
        parts.append("")

    pct = (100 * used / budget) if budget else 0
    parts.append(
        f"**Budget:** {used:,} / {budget:,} tokens ({pct:.0f}%) "
        f"• **Selected:** {len(nodes)} nodes • **Dropped:** {dropped}"
    )
    parts.append("")

    walk_line = _walk_verified_line(walk)
    if walk_line:
        parts.append(walk_line)
        parts.append("")

    if symbol_seeds:
        parts.append("**Touched symbols**")
        for s in symbol_seeds[:10]:
            parts.append(f"- `{s}`")
        if len(symbol_seeds) > 10:
            parts.append(f"- … and {len(symbol_seeds) - 10} more")
        parts.append("")

    if file_seeds:
        parts.append("**Changed files** (no symbol-level context — non-code, "
                     "config, or a new file the index hasn't seen yet)")
        for s in file_seeds[:10]:
            parts.append(f"- `{s}`")
        if len(file_seeds) > 10:
            parts.append(f"- … and {len(file_seeds) - 10} more")
        parts.append("")

    if touched:
        parts.append("<details><summary>Touched symbol locations</summary>")
        parts.append("")
        for n in touched:
            loc = _loc(n)
            parts.append(f"- `{n.get('fqn', '')}` — `{loc}`")
        parts.append("")
        parts.append("</details>")
        parts.append("")

    parts.append("<details><summary>LLM-ready context (paste into your reviewer model)</summary>")
    parts.append("")
    parts.append("```markdown")
    parts.append(context_text.rstrip() or "(empty)")
    parts.append("```")
    parts.append("")
    parts.append("</details>")
    parts.append("")

    if breakdown:
        parts.append("<details><summary>Selection breakdown</summary>")
        parts.append("")
        parts.append("| Reason | Count |")
        parts.append("|---|---|")
        for r in REASON_ORDER:
            if breakdown.get(r):
                parts.append(f"| {REASON_LABEL[r]} | {breakdown[r]} |")
        parts.append("")
        parts.append("</details>")
        parts.append("")

    if notes:
        parts.append("**Notes**")
        for n in notes:
            parts.append(f"- {n}")
        parts.append("")

    parts.append("<sub>Generated by `knowstack pr-context` — edit `.github/workflows/pr-context.yml` to tune the token budget or model.</sub>")
    return "\n".join(parts)


def _walk_verified_line(walk: dict | None) -> str:
    """Render walk's real tokenizer/cost/secret-scan numbers next to
    KnowStack's char-based estimate above, if a walk report was supplied.

    KnowStack's own budget math is an admitted placeholder (chars/3.5, see
    pr_context/budget.py) — walk's `internal/tokenizer` is a real BPE
    approximation, so the two numbers are expected to differ.
    """
    if not walk:
        return ""
    tokens = walk.get("token_count")
    cost = walk.get("total_cost_usd")
    has_secrets = walk.get("has_secrets")
    finding_count = walk.get("secret_findings_count")
    warnings = walk.get("warnings") or []
    if tokens is None:
        return ""

    bits = [f"**walk-verified:** {int(tokens):,} tokens"]
    if isinstance(cost, (int, float)):
        bits.append(f"(${cost:.4f} est.)")
    if has_secrets:
        count = f"{finding_count} " if finding_count else ""
        bits.append(f"• ⚠ **{count}secret(s) found and redacted by `walk scrub`**")
    elif warnings:
        bits.append(f"• {len(warnings)} warning(s)")
    return " ".join(bits)


def _loc(node: dict) -> str:
    fp = node.get("file_path") or ""
    sl = node.get("start_line")
    el = node.get("end_line")
    if sl and el and el != sl:
        return f"{fp}:{sl}-{el}"
    if sl:
        return f"{fp}:{sl}"
    return fp or "?"


def _empty_comment(reason: str) -> str:
    return "\n".join([
        MARKER,
        "### KnowStack PR review context",
        "",
        f"_{reason}_",
        "",
        "<sub>Generated by `knowstack pr-context`.</sub>",
    ])


# ── io ──────────────────────────────────────────────────────────────────────


def _read_input(argv: list[str]) -> str:
    if len(argv) > 1 and argv[1] != "-":
        return Path(argv[1]).read_text(encoding="utf-8")
    return sys.stdin.read()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

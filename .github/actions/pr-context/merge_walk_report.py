"""Merge `walk scrub --json` and `walk analyze --json` output into one blob.

Used by `.github/actions/pr-context/action.yml`'s walk-pipe step. `walk
analyze` runs on the *already-scrubbed* text (so token counts reflect what
actually gets sent), which means its own `has_secrets` is always false —
scrub already redacted anything it would have flagged. This script folds
scrub's findings back in so the merged report — what format_comment.py
renders as the "walk-verified" line — still surfaces that secrets were
found and redacted, not just that none remain.

Usage: merge_walk_report.py <scrub.json> <analyze.json> [output.json]
Writes to stdout if no output path is given.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def merge(scrub: dict, analyze: dict) -> dict:
    merged = dict(analyze)
    merged["has_secrets"] = bool(scrub.get("has_secrets", False))
    merged["secret_findings_count"] = len(scrub.get("findings") or [])
    # format_comment.py must render this instead of the raw context_text
    # whenever it's present — otherwise a redacted secret still ends up
    # posted verbatim in the "LLM-ready context" block below the summary
    # line that correctly reports it as redacted.
    merged["clean_context"] = scrub.get("clean", "")
    return merged


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        sys.stderr.write("usage: merge_walk_report.py <scrub.json> <analyze.json> [output.json]\n")
        return 2

    scrub = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    analyze = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
    merged = merge(scrub, analyze)

    out = json.dumps(merged, indent=2)
    if len(argv) > 3:
        Path(argv[3]).write_text(out, encoding="utf-8")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

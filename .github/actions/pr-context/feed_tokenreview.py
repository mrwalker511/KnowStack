"""Record a PR's walk-scrubbed review context as a TokenReview history entry.

Used by `.github/actions/pr-context/action.yml`'s TokenReview step, which is
disabled unless the `tokenreview-url` input is set (see that file's comments
for why: TokenReview is a local, single-user app by default, and most CI
runners can't reach one running on a developer's machine).

Reuses TokenReview's existing pipeline unmodified:
  POST /api/parse-logs          — turn the context text into a LogTurn[]
  POST /api/analyze-and-optimize — score it (or fall back locally, TokenReview-side)
  POST /api/history              — persist it, tagged source="pr-context"

This script is advisory: any failure (TokenReview unreachable, non-2xx,
malformed response) is logged to stderr and swallowed. It must never fail
the PR-context action, since the context comment is the primary deliverable.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime

SCHEMA_VERSION = "1"


def build_turns_payload(context_text: str) -> list[dict]:
    """The context bundle becomes a single synthetic user turn."""
    return [
        {
            "role": "user",
            "content": context_text,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    ]


def build_history_payload(
    analysis: dict,
    turns: list[dict],
    *,
    file_name: str,
    walk_session_id: str | None,
) -> dict:
    """Map TokenReview's OptimizationAnalysis shape to its HistoryItem POST body."""
    return {
        "schema_version": SCHEMA_VERSION,
        "fileName": file_name,
        "summary": analysis.get("summary", ""),
        "promptDebt": analysis.get("debtScore", 0),
        "tokenEfficiency": analysis.get("efficiencyScore", 0),
        "redundantContext": analysis.get("redundantContextEstimate", 0),
        "originalPromptSample": analysis.get("originalPromptSelected", ""),
        "optimizedPromptSample": analysis.get("optimizedPromptSelected", ""),
        "turnsCount": len(turns),
        "turns": turns,
        "source": "pr-context",
        "walkSessionId": walk_session_id,
    }


def _post_json(url: str, payload: dict, *, write_token: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if write_token:
        headers["X-TokenReview-Write-Token"] = write_token
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run(
    base_url: str,
    write_token: str,
    context_text: str,
    file_name: str,
    walk_session_id: str | None,
) -> bool:
    """Returns True if the entry was recorded, False on any advisory failure."""
    if not context_text.strip():
        sys.stderr.write("feed_tokenreview: empty context, nothing to record\n")
        return False

    base_url = base_url.rstrip("/")
    turns = build_turns_payload(context_text)

    try:
        parsed = _post_json(
            f"{base_url}/api/parse-logs",
            {
                "content": json.dumps(turns),
                "fileName": file_name,
            },
        )
        parsed_turns = parsed.get("turns", turns)

        analysis_resp = _post_json(
            f"{base_url}/api/analyze-and-optimize",
            {
                "turns": parsed_turns,
                "fileName": file_name,
            },
        )
        analysis = analysis_resp.get("analysis", {})

        history_payload = build_history_payload(
            analysis, parsed_turns, file_name=file_name, walk_session_id=walk_session_id
        )
        _post_json(f"{base_url}/api/history", history_payload, write_token=write_token)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as exc:
        sys.stderr.write(f"feed_tokenreview: could not record to TokenReview ({exc})\n")
        return False

    return True


def main(argv: list[str]) -> int:
    if len(argv) < 5:
        sys.stderr.write(
            "usage: feed_tokenreview.py <base-url> <write-token> <context-file> "
            "<file-name> [walk-session-id]\n"
        )
        return 0  # advisory — never fail CI on a usage error either

    base_url, write_token, context_path, file_name = argv[1], argv[2], argv[3], argv[4]
    walk_session_id = argv[5] if len(argv) > 5 and argv[5] else None

    try:
        with open(context_path, encoding="utf-8") as f:
            context_text = f.read()
    except OSError as exc:
        sys.stderr.write(f"feed_tokenreview: could not read context file ({exc})\n")
        return 0

    ok = run(base_url, write_token, context_text, file_name, walk_session_id)
    print("recorded" if ok else "skipped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

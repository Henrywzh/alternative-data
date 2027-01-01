#!/usr/bin/env python3
"""Open or close an issue for each workflow that keeps failing."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import sys
from pathlib import Path


SRC_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--dry-run", action="store_true", help="Report without touching any issue.")
    args = parser.parse_args(argv)

    from ops_control.failure_streaks import alert_failure_streaks
    from ops_control.github_api import GITHUB_API, request_json

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not args.repo or not token:
        raise SystemExit("GITHUB_REPOSITORY and GITHUB_TOKEN are required")

    def request(path: str, *, method: str = "GET", payload: dict | None = None):
        return request_json(GITHUB_API + path, token=token, method=method, payload=payload)

    done = alert_failure_streaks(
        repository=args.repo, request=request, now=datetime.now(timezone.utc), dry_run=args.dry_run
    )
    print(json.dumps(done, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

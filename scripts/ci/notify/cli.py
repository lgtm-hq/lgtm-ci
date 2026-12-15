#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the Slack or Discord action with inputs supplied through the environment."""

import argparse
import os
import sys
from pathlib import Path

# Isolated mode excludes the script directory as well as the caller's checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# pylint: disable-next=wrong-import-position
from notify import deliver, payload  # noqa: E402


def _output(delivered: bool) -> None:
    """Append the delivery result when running as a GitHub Actions step."""
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a", encoding="utf-8") as output:
            print(f"delivered={str(delivered).lower()}", file=output)


def main(argv: list[str] | None = None) -> int:
    """Print a dry run or send the payload, returning the action exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", required=True, choices=["slack", "discord"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    action = f"notify-{args.platform}"
    url = os.environ.get("WEBHOOK_URL", "")
    try:
        body = payload.build(platform=args.platform, env=os.environ)
    except ValueError as exc:
        message = str(exc).replace(url, "[redacted]") if url else str(exc)
        print(
            f"notify: {message}".replace("\r", r"\r").replace("\n", r"\n"),
            file=sys.stderr,
        )
        return 1
    if args.dry_run or os.environ.get("DRY_RUN") == "true":
        print(
            f"[INFO] {action}: dry-run enabled; printing payload instead of delivering",
            file=sys.stderr,
        )
        print(body)
        _output(False)
        return 0
    if not url:
        print("WEBHOOK_URL is required", file=sys.stderr)
        return 1
    sent = deliver.send(url=url, payload=body)
    _output(sent)
    if not sent:
        print(f"[ERROR] {action}: delivery failed", file=sys.stderr)
        return 1
    print(f"[SUCCESS] {action}: notification sent", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

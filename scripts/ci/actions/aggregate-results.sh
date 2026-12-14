#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Purpose: Aggregate per-leg results.v1 documents (#1080) for any language family.
#
# Reads every results.json under RESULTS_DIR (one per matrix leg, as the
# runner uploaded it), sums the counts, averages coverage, and publishes the
# aggregate as step outputs. Optionally writes the aggregate as one
# results.v1 document for the publishers.
#
# Environment:
#   RESULTS_DIR       (required) Directory containing per-leg results.json files.
#   MATRIX_JSON       (optional) Matrix JSON to validate the leg count against.
#   AGGREGATE_OUTPUT  (optional) Path to write the aggregated results.v1 document.
#   TESTS_TOTAL_EXCLUDES_SKIPPED  (optional) "true": the tests-total output is
#                     passed + failed (the Rust reusable's historical meaning);
#                     counts.total in the document stays inclusive.
#
# Outputs (GITHUB_OUTPUT): tests-passed, tests-failed, tests-skipped,
#   tests-total, tests-xfailed, tests-xpassed (0 when no leg has them, #1702),
#   coverage-percent, status, passed.
#   coverage-percent is the single leg's value verbatim, or the mean of the
#   legs that report coverage formatted to two decimals; empty without
#   coverage. passed is true when no leg is failed or error (a no-tests leg
#   is not a failure, as before the contract).
#   A leg's "incomplete" reason (#1531) is carried into the aggregate
#   document, joined with "; " across legs.
#   counts.xfailed and counts.xpassed (#1685) are summed, a leg without them
#   counting 0; the aggregate carries each only when some leg has it. The
#   legs' expected_failures lists are joined in leg order, an entry equal to
#   one already listed dropped, and cut at 50 again; omitted is the legs'
#   own omitted counts plus what the cut dropped. The legs' unexpected_passes
#   lists (#1831) are merged the same way, an id already listed dropped; the
#   aggregate carries the property only when some leg has it.

set -euo pipefail

: "${RESULTS_DIR:?RESULTS_DIR is required}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)"
# shellcheck source=../lib/testing/results.sh
source "$SCRIPT_DIR/../lib/testing/results.sh"

schema="$(results_v1_schema)"

# Every leg must be a valid contract document before anything is summed.
while IFS= read -r file; do
	results_v1_validate "$file" "$schema"
done < <(find "$RESULTS_DIR" -type f -name 'results.json' | LC_ALL=C sort)

python3 -I - "$RESULTS_DIR" "${AGGREGATE_OUTPUT:-}" <<'PY'
from __future__ import annotations

import json
import os
import sys
from decimal import Decimal
from pathlib import Path


def load(path: Path) -> dict:
    """Load a results.v1 document keeping float literals verbatim."""
    return json.loads(path.read_text(encoding="utf-8"), parse_float=str)


def as_int(value: object) -> int:
    """Integral JSON number (1, 1.0, 1e0 all validate as integer) to int."""
    return int(Decimal(str(value)))


results_dir = Path(sys.argv[1])
aggregate_output = sys.argv[2]
legs = sorted(results_dir.glob("**/results.json"))
if not legs:
    print(f"No results.json documents found in {results_dir}", file=sys.stderr)
    raise SystemExit(1)

github_output = os.environ.get("GITHUB_OUTPUT")
if not github_output:
    print("GITHUB_OUTPUT is required", file=sys.stderr)
    raise SystemExit(1)

matrix_json = os.environ.get("MATRIX_JSON", "")
if matrix_json:
    matrix = json.loads(matrix_json)
    expected = len(matrix.get("include", []))
    if len(legs) != expected:
        print(
            f"Expected {expected} matrix results, found {len(legs)} in {results_dir}",
            file=sys.stderr,
        )
        raise SystemExit(1)

docs = [load(leg) for leg in legs]
passed = sum(as_int(d["counts"]["passed"]) for d in docs)
failed = sum(as_int(d["counts"]["failed"]) for d in docs)
skipped = sum(as_int(d["counts"]["skipped"]) for d in docs)
total = sum(as_int(d["counts"]["total"]) for d in docs)
# Optional counts (#1685): summed only when some leg reports them.
optional_counts = {
    key: sum(as_int(d["counts"].get(key, 0)) for d in docs)
    for key in ("xfailed", "xpassed")
    if any(key in d["counts"] for d in docs)
}
XFAIL_MAX_TESTS = 50  # schemas/results.v1.json expected_failures.tests maxItems
xfail_docs = [d["expected_failures"] for d in docs if "expected_failures" in d]
expected_failures: dict | None = None
if xfail_docs:
    listed: list[dict] = []
    seen: set[tuple[str, str]] = set()
    omitted = sum(as_int(x["omitted"]) for x in xfail_docs)
    for entry in (t for x in xfail_docs for t in x["tests"]):
        key = (entry["id"], entry["reason"])
        if key in seen:
            continue
        seen.add(key)
        if len(listed) < XFAIL_MAX_TESTS:
            listed.append({"id": entry["id"], "reason": entry["reason"]})
        else:
            omitted += 1
    expected_failures = {"tests": listed, "omitted": omitted}
# Unexpected passes by id (#1831), merged as expected_failures is; no leg
# with the property means no property in the aggregate.
XPASS_MAX_TESTS = 50  # schemas/results.v1.json unexpected_passes.tests maxItems
xpass_docs = [d["unexpected_passes"] for d in docs if "unexpected_passes" in d]
unexpected_passes: dict | None = None
if xpass_docs:
    xpass_listed: list[dict] = []
    xpass_seen: set[str] = set()
    xpass_omitted = sum(as_int(x["omitted"]) for x in xpass_docs)
    for entry in (t for x in xpass_docs for t in x["tests"]):
        if entry["id"] in xpass_seen:
            continue
        xpass_seen.add(entry["id"])
        if len(xpass_listed) < XPASS_MAX_TESTS:
            xpass_listed.append({"id": entry["id"]})
        else:
            xpass_omitted += 1
    unexpected_passes = {"tests": xpass_listed, "omitted": xpass_omitted}
duration = sum(as_int(d["duration_ms"]) for d in docs)
total_output = total
if os.environ.get("TESTS_TOTAL_EXCLUDES_SKIPPED", "") == "true":
    total_output = passed + failed
coverage_raw = [d["coverage"]["lines"] for d in docs if "coverage" in d]
statuses = [d["status"] for d in docs]

coverage_percent = ""
coverage_value: object = None
if len(coverage_raw) == 1:
    # One leg: its literal, so a caller sees exactly what the runner wrote.
    coverage_percent = str(coverage_raw[0])
    coverage_value = coverage_raw[0]
elif coverage_raw:
    mean = sum(float(v) for v in coverage_raw) / len(coverage_raw)
    coverage_percent = f"{mean:.2f}"
    coverage_value = coverage_percent

# Precedence error > failed > no-tests > passed: one empty leg is not a
# passing matrix, so no-tests wins over passed as well.
if any(s == "error" for s in statuses):
    status = "error"
elif any(s == "failed" for s in statuses):
    status = "failed"
elif any(s == "no-tests" for s in statuses):
    status = "no-tests"
else:
    status = "passed"
# `passed` keeps the pre-contract meaning (no leg failed): a no-tests leg
# (vitest passWithNoTests, nextest --no-tests=pass) is not a failure, while
# the aggregate `status` still says no-tests.
all_passed = all(s in ("passed", "no-tests") for s in statuses)

with Path(github_output).open("a", encoding="utf-8") as output:
    output.write(f"tests-passed={passed}\n")
    output.write(f"tests-failed={failed}\n")
    output.write(f"tests-skipped={skipped}\n")
    output.write(f"tests-total={total_output}\n")
    output.write(f"tests-xfailed={optional_counts.get('xfailed', 0)}\n")
    output.write(f"tests-xpassed={optional_counts.get('xpassed', 0)}\n")
    output.write(f"coverage-percent={coverage_percent}\n")
    output.write(f"status={status}\n")
    output.write(f"passed={str(all_passed).lower()}\n")

if aggregate_output:
    # Serialise with the raw float literals re-inserted so the aggregate
    # carries the same number text as the legs.
    artifacts = [a for d in docs for a in d["artifacts"]]
    tools = sorted({d["tool"] for d in docs})
    doc: dict = {
        "tool": tools[0] if len(tools) == 1 else "+".join(tools),
        "status": status,
        "counts": {
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "total": total,
            **optional_counts,
        },
        "duration_ms": duration,
    }
    if coverage_value is not None:
        doc["coverage"] = {"lines": None}
    doc["artifacts"] = artifacts
    doc["source"] = {
        "runner": "aggregate-results",
        "version": docs[0]["source"]["version"],
    }
    incomplete = [d["incomplete"] for d in docs if d.get("incomplete")]
    if incomplete:
        doc["incomplete"] = "; ".join(incomplete)
    if expected_failures is not None:
        doc["expected_failures"] = expected_failures
    if unexpected_passes is not None:
        doc["unexpected_passes"] = unexpected_passes
    text = json.dumps(doc, indent=2)
    if coverage_value is not None:
        # Only coverage.lines has this key. JSON escapes quotes inside test ids.
        text = text.replace('"lines": null', f'"lines": {coverage_value}', 1)
    out = Path(aggregate_output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text + "\n", encoding="utf-8")
PY

if [[ -n "${AGGREGATE_OUTPUT:-}" ]]; then
	results_v1_validate "$AGGREGATE_OUTPUT" "$schema"
fi

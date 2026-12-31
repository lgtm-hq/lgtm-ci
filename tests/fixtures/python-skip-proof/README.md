# Python skip proof source (part of #1297)

The callers use the production reusable at published v0.83.12, immutable
`e119ddbc8ba1fe611ed10163b2b2748d5148ab6a`. Its Python inputs, outputs and skip
behavior are unchanged from merged #1301
(`1c4ae704f8f81ea8a856d1d240f254a64f90d2ad`); later Docker-preset data changes
do not affect the Python route.
It runs on real main push and merge group events, and no longer on pull requests
(#2088). The header of `proof-python-skip.yml` maps each guarantee to the test that
holds it against the current workflow. No dispatch input impersonates an event. No
consumer filtering is enabled.

The positive workflow adds four reusable calls (five test legs on the full route,
plus prepare/aggregate jobs) to each eligible event. This ongoing proof overhead
is unmeasured; review retiring the workflow after hosted acceptance closes.

The four stable callers are `single`, `matrix`, `empty`, and `commas`, with distinct
literal job names and artifact prefixes. The matrix requests 3.12 and 3.13;
empty/comma-only strings fall back to one 3.12 leg. Preserve IDs, names, versions
and pins. The observer requires full counts (single/empty/commas: 1; matrix: 2),
even though `pipeline-skip` is true: only a pull request run may skip.

This is an independent uv project/workspace with its own committed lockfile.
`uv lock --project tests/fixtures/python-skip-proof --check` validates that lock;
production runs frozen sync from this directory. The root pytest configuration
selects `tests/python`, while this project selects only `tests/pass`. The
`controls/failure.py` and `controls/sleep.py` filenames are outside default pytest
discovery and require explicit selection. The sleeping control is bounded to
90 seconds and emits a start marker with pytest capture disabled.

The negative workflow is dispatch-only. Its sole required input is `case`:

| case | Required ref | Actual expected result |
| --- | --- | --- |
| `pytest-failure` | `proof/1297-negative` | failure; passed=false, counts 0/1/1 |
| `cancel` | `proof/1297-cancel` | cancelled; delivered passed must not be true |

The procedural guard checks the exact event/repository/ref and rejects open PRs
on that ref; API errors fail closed. It runs from the dispatched ref's reviewed
source, which a workflow-editing writer can change; it is not an immutable
enforcement boundary. Parent must create a fresh exclusive commit with no open
PR and verify its SHA is absent from all mergeable heads before dispatch. Keep
these refs exclusive until runs settle. Never dispatch on main or the source PR.
A successful observer cannot make a failed child workflow green. Letting the
sleep complete is not cancellation proof. Whole-workflow cancellation can prevent
the always observer from running; absent artifacts/outputs remain unknown.
Pytest-failure acceptance requires the single failing control's delivered counts;
setup failure or missing outputs cannot certify it. Parent must also retain the
actual step log identifying `controls/failure.py::test_failure` and its intentional
assertion. Cancellation may retain missing outputs without inferring test failure.

Every observer retains exact raw `toJSON(needs)`, parsed results, unmodified string
outputs, event, head/evaluated SHA, ref, run ID and attempt before asserting. A
missing output is never converted into a fabricated cancelled output. Artifacts
expire after seven days; parent must retain raw evidence externally before expiry
or owned-ref cleanup. Do not delete red/cancelled runs.

Hosted evidence for the pinned workflow: pull request run 52924512870 (skip, all
four shapes), main push run 52924445097 (full execution), and the dispatched runs
41577423336 (pytest failure) and 41577800986 (cancellation). Not recorded here:
draft and draft override runs, and any merge group run; `main` has no merge queue
rule, so that one is not obtainable now. The lightweight invalid-preset
failure needs a separately owned non-merging proof-ref PR because dispatch cannot
exercise PR-only skip; it is deliberately absent from automatic source/main
controls. Keep genuine red results and close that proof PR without merging.
Unknown-path classification, eligible workload, actual overhead and savings
remain unmeasured. #1298 supersession probes are separate and unchanged.

Local YAML/expression tests are source checks, not hosted acceptance. No measured
savings are claimed.

# SPDX-License-Identifier: MIT
"""Every script that asks GitHub, run once for each kind of server (#2183)."""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that
from gh_recorder import Recorder

CI = Path(__file__).resolve().parents[2] / "scripts/ci"
RUN, MACHINE = "token-of-this-run", "token-of-the-machine"
SHA = "a" * 40
SERVERS = {
    "https://github.com": "https://api.github.com/",
    "https://acme.ghe.com": "https://api.acme.ghe.com/",
    "https://git.example.com": "https://git.example.com/api/v3/",
}
#: What the scripts want to know, for all of them together.
ENV = {
    "GH_REPO": "o/r",
    "APPROVAL_ENVIRONMENT": "publish",
    "ARTIFACT_NAME": "github-pages",
    "ARTIFACTS_DIR": "packed",
    "BRANCH": "main",
    "CANDIDATE_SHA": SHA,
    "CHECKSUMS_FILE": "SHA256SUMS",
    "CODEOWNERS_PATH": "CODEOWNERS",
    "GATE_WORKFLOW": "gate.yml",
    "GH_CMD_TIMEOUT": "20",
    "GITHUB_ACTIONS": "true",
    "GITHUB_EVENT_NAME": "push",
    "GITHUB_EVENT_PATH": "event.json",
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_REPOSITORY": "o/r",
    "GITHUB_REPOSITORY_OWNER": "o",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_RUN_ID": "1",
    "GITHUB_SHA": SHA,
    "GITHUB_WORKFLOW": "w",
    "GITHUB_WORKFLOW_REF": "o/r/.github/workflows/a.yml@refs/heads/main",
    "HEAD_SHA": SHA,
    "INPUT_SCAN_PATHS": "workflows",
    "INPUT_VERIFY_TAGS": "true",
    "MAX_API_ERRORS": "1",
    "NEXT_VERSION": "1.2.3",
    "ORDER": ".",
    "OUTPUT_PATH": "metadata.json",
    "OWNER": "o",
    "PACKAGES_DIR": "packed",
    "PR_AUTHOR": "someone",
    "PR_FILES_JSON": "files.json",
    "PR_NUMBER": "1",
    "REF": "main",
    "RELEASE_MANIFEST": "packed/SHA256SUMS",
    "RELEASE_TAG": "v1.2.3",
    "REPO": "o/r",
    "REPOSITORY": "o/r",
    "RESOLVE_RESULT": "failure",
    "SIGNER_REPO": "o/r",
    "SIGNER_WORKFLOW": "build.yml",
    "SOURCE_RUN_ID": "1",
    "SOURCE_WORKFLOW": "a.yml",
    "TAG": "v1.2.3",
    "THRESHOLD_MINUTES": "5",
    "TIMEOUT_SECONDS": "0",
    "TRACKING_KEY": "publish",
    "WAIT_BUDGET_SECONDS": "0",
    "WATCH_WORKFLOW": "publish.yml",
    "WORKFLOW": "build.yml",
    "WORKFLOW_KEY": "publish",
}
#: Each script, its arguments, and what it alone needs.
SCRIPTS: dict[str, tuple[list[str], dict[str, str]]] = {
    "actions/all-checks-gate-rerun.sh": ([], {}),
    "actions/all-checks-gate.sh": ([], {}),
    "actions/assign-codeowner.sh": ([], {}),
    "actions/check-pages-commit-current.sh": ([], {}),
    "actions/delete-run-pages-artifacts.sh": ([], {}),
    "actions/generate-file-breakdown.sh": ([], {"STEP": "fetch"}),
    "actions/npm/verify-artifacts.sh": ([], {}),
    "actions/post-pr-comment.sh": (
        [],
        {"STEP": "post", "MARKER": "m", "MODE": "upsert", "BODY_FILE": "CODEOWNERS"},
    ),
    "actions/run-ai-review.sh": ([], {"STEP": "size", "MAX_DIFF_LINES": "5"}),
    "actions/validate-action-pinning.sh": ([], {"ANSWER": SHA}),
    "actions/verify-attestation.sh": (
        [],
        {"STEP": "verify", "TARGET": "oci://x.example/i", "TARGET_TYPE": "image"},
    ),
    "actions/wait-for-artifacts.sh": (["1", "x-*"], {}),
    "maintenance/open-registry-health-issue.sh": ([], {}),
    "org/export-ruleset.sh": (["name", "1"], {}),
    "org/list-rulesets.sh": ([], {}),
    "org/sync-ruleset.sh": (["--apply", "--id", "1", "ruleset.json"], {"ANSWER": "n"}),
    "release/check-version-pr-merge-queue.sh": ([], {"PR_NUMBER": ""}),
    "release/create-github-release.sh": ([], {"GH_EXIT": "1"}),
    "release/enable-auto-merge.sh": ([], {}),
    "release/get-pr-author.sh": ([], {}),
    "release/recover/detect-channels.sh": ([], {}),
    "release/recover/download-artifacts.sh": ([], {"NPM_ARTIFACT": "a"}),
    "release/recover/record-recovery.sh": ([], {}),
    "release/recover/redispatch-homebrew.sh": ([], {}),
    "release/recover/resolve-tag.sh": ([], {}),
    "release/recover/verify-recovery-artifacts.sh": ([], {}),
    "release/report-pending-approval.sh": ([], {}),
    "release/report-release-failure.sh": (["notify_failure"], {}),
    "release/write-release-metadata.sh": ([], {}),
    "security/check-vuln-suppressions.sh": ([], {}),
    "security/open-trivyignore-pr.sh": ([], {}),
    "site/check-pages-candidate.sh": ([], {}),
}


@pytest.fixture(name="gh")
def fixture_gh(tmp_path: Path) -> Recorder:
    """Return the stand-in for ``gh``, in a folder with what the scripts read."""
    gh = Recorder(tmp_path)
    for folder in ("workflows", "packed"):
        (tmp_path / folder).mkdir()
    gh.program("npm", '#!/bin/sh\necho \'[{"files": [{"path": "a.tgz"}]}]\'\n')
    run = {"id": 1, "path": ".github/workflows/x.yml", "head_sha": SHA}
    run |= {"status": "completed", "conclusion": "success", "run_attempt": 2}
    run |= {"updated_at": "2026-01-01T00:00:00Z", "event": "pull_request"}
    (gh.folder / "event.json").write_text(json.dumps({"workflow_run": run}))
    (gh.folder / "CODEOWNERS").write_text("* @somebody\n")
    (gh.folder / "workflows/a.yml").write_text(f"- uses: actions/x@{SHA} # v1.2.3\n")
    (gh.folder / "packed/a.tgz").write_text("a")
    digest = hashlib.sha256(b"a").hexdigest()
    (gh.folder / "packed/SHA256SUMS").write_text(f"{digest}  a.tgz\n")
    (gh.folder / "packed/package.json").write_text("{}")
    (gh.folder / "ruleset.json").write_text(json.dumps({"name": "n", "rules": []}))
    return gh


@pytest.fixture(name="env", params=SERVERS)
def fixture_env(gh: Recorder, request: pytest.FixtureRequest) -> dict[str, str]:
    """Return the variables of a run on one of the servers."""
    return {
        **ENV,
        "GH_ENTERPRISE_TOKEN": MACHINE,
        "GH_TOKEN": RUN,
        "GITHUB_SERVER_URL": request.param,
        "GITHUB_STEP_SUMMARY": str(gh.folder / "summary"),
        "GITHUB_TOKEN": RUN,
        "RUNNER_TEMP": str(gh.folder),
    }


def _own(env: dict[str, str]) -> set[tuple[str, str]]:
    """Return the one host and token that a call may have."""
    return {(env["GITHUB_SERVER_URL"].removeprefix("https://"), RUN)}


@pytest.mark.parametrize("script", SCRIPTS)
def test_a_script_asks_the_server_of_its_run_alone(
    gh: Recorder, env: dict[str, str], script: str
) -> None:
    """With the token of the run, whatever the machine has."""
    if "pinning" in script:
        gh.program("git", "#!/bin/sh\nexit 128\n")  # it asks no real server
    words, more = SCRIPTS[script]
    calls = gh.run("bash", str(CI / script), *words, **(env | more))
    assert_that(calls).described_as(gh.said).is_not_empty()
    assert_that({call[:2] for call in calls}).is_equal_to(_own(env))


@pytest.fixture(name="load")
def fixture_load(
    load_script: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
    gh: Recorder,
    env: dict[str, str],
) -> Iterator[Callable[[str], ModuleType]]:
    """Load a script in this run, and forget it: it can keep the server."""
    before = dict(sys.modules)
    (gh.folder / "asked").touch()
    for name, value in (gh.base | env).items():
        monkeypatch.setenv(name, value)
    yield lambda name: load_script(f"scripts/ci/{name}")
    for name in set(sys.modules) - set(before):
        del sys.modules[name]
    sys.modules.update(before)


#: Python that starts ``gh``: a module, and a call that reaches it.
STARTS: dict[str, Callable[[Any, Path], object]] = {
    "actions/reconcile_check_retries.py": lambda module, work: module.api("x", work),
    "actions/sbom_release_mode.py": lambda module, _: module.run_gh(["api", "x"]),
    "actions/sbom_release_plan.py": lambda module, _: module.gh(["api", "x"]),
    "catalog/consumer_scan.py": lambda module, _: module.gh("api", "x"),
    "lib/github_host.py": lambda module, _: module.subprocess.run(
        [module.launcher(), "api", "x"], check=True
    ),
    "maintenance/measure-actions.py": lambda module, work: module.API(work, 60).get(
        "x"
    ),
    "maintenance/measure_bats_shards.py": lambda module, _: module.get("x"),
    "release/tool_pin_api.py": lambda module, _: module.gh_api("x"),
}


@pytest.mark.parametrize("script", STARTS)
def test_python_starts_gh_for_the_server_of_its_run(
    load: Callable[[str], ModuleType], gh: Recorder, env: dict[str, str], script: str
) -> None:
    """The stand-in has no real answer; only the call is looked at."""
    try:
        STARTS[script](load(script), gh.folder)
    except Exception as error:  # noqa: BLE001 # pylint: disable=broad-exception-caught
        print(error)
    assert_that({call[:2] for call in gh.calls()}).is_equal_to(_own(env))


#: Python that sends the token itself.
SENDS: dict[str, Callable[[Any], object]] = {
    "actions/python-skip-proof-observe.py": lambda module: module.guard(),
    "release/release_channel_http.py": lambda module: module.fetch(
        f"{module.GITHUB_API}/repos/o/r"
    ),
    "runners/runner_governor.py": lambda module: module.github(),
}


@pytest.mark.parametrize("script", SENDS)
def test_python_sends_the_token_to_the_server_of_its_run(
    load: Callable[[str], ModuleType],
    monkeypatch: pytest.MonkeyPatch,
    env: dict[str, str],
    script: str,
) -> None:
    """A request of its own goes to the API of that server."""
    sent: list[tuple[str, str]] = []

    def connect(_: Any, request: urllib.request.Request, **__: Any) -> None:
        """Write a request down and send nothing."""
        sent.append((request.full_url, str(request.get_header("Authorization"))))
        raise urllib.error.URLError("not sent")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", connect)
    proof = {"PROOF_CASE": "cancel", "PROOF_REPOSITORY": "lgtm-hq/lgtm-ci"}
    proof |= {"PROOF_REF": "refs/heads/proof/1297-cancel", "PROOF_TOKEN": RUN}
    for name, value in (proof | {"GITHUB_EVENT_NAME": "workflow_dispatch"}).items():
        monkeypatch.setenv(name, value)
    with pytest.raises(Exception, match=r"not sent|failed"):
        SENDS[script](load(script))
    assert_that(sent).is_length(1)
    assert_that(sent[0][0]).starts_with(SERVERS[env["GITHUB_SERVER_URL"]])
    assert_that(sent[0][1]).is_equal_to(f"Bearer {RUN}")

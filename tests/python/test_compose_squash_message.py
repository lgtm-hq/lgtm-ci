# SPDX-License-Identifier: MIT
"""Tests for ``scripts/ci/actions/compose_squash_message.py`` (#1797).

The message a squash merge will produce is composed for every squash setting
combination, from a fake API, and the expected texts are the shapes GitHub
produced for real pull requests: ``<title> (#N)``, then a blank line and a body
that is the wrapped description (``PR_BODY``), or the commit bodies listed as
``* <title>`` entries (``COMMIT_MESSAGES``). The API not exposing the settings
gives the title-only fallback, and an allow-list without the image hosts skips.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from assertpy import assert_that

SCRIPT = "scripts/ci/actions/compose_squash_message.py"
LONG_LINE = ("word " * 40).strip()  # 199 characters of breakable prose
LONG_URL = "https://example.com/" + "a" * 120  # one 140-character word
TITLE = "feat(x): add x (#7)"
LIST_BODY = "* feat(x): first\n\nFirst body.\n\n* fix(x): second"
MINIMAL = "github.com:443 api.github.com:443"
PACKAGES = f"{MINIMAL} ghcr.io:443 pkg-containers.githubusercontent.com:443"


@pytest.fixture(name="csm")
def csm_fixture(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the compose script."""
    return load_script(SCRIPT)


def commit(message: str, parents: int = 1) -> dict[str, Any]:
    """Build one item of a pull request's commit list."""
    return {"commit": {"message": message}, "parents": [{}] * parents}


def pr(
    title: str = "feat(x): add x",
    body: str | None = "",
    number: int = 7,
) -> dict[str, Any]:
    """Build a pull request document."""
    return {"number": number, "title": title, "body": body}


ONE = [commit("feat(x): the commit\n\nWhy it exists.\nRefs: #3")]
MANY = [
    commit("feat(x): first\n\nFirst body."),
    commit("fix(x): second"),
    commit("Merge branch 'main' into feat/x", parents=2),
]


def test_pr_title_blank_is_the_title_with_the_number(csm: ModuleType) -> None:
    """PR_TITLE + BLANK gives the PR title and (#N), no body."""
    out = csm.compose(pr(), ONE, "PR_TITLE", "BLANK")
    assert_that(out).is_equal_to(f"{TITLE}\n")


def test_pr_title_pr_body_appends_the_description(csm: ModuleType) -> None:
    """PR_TITLE + PR_BODY puts the PR description after a blank line."""
    page = pr(body="## Summary\n\nDoes x.")
    out = csm.compose(page, [], "PR_TITLE", "PR_BODY")
    assert_that(out).is_equal_to(f"{TITLE}\n\n## Summary\n\nDoes x.\n")


def test_pr_body_empty_or_missing_adds_no_body(csm: ModuleType) -> None:
    """PR_BODY with an empty or null description is the title alone."""
    for body in ("", None, "  \n\n"):
        out = csm.compose(pr(body=body), [], "PR_TITLE", "PR_BODY")
        assert_that(out).is_equal_to(f"{TITLE}\n")


def test_pr_title_commit_messages_lists_every_commit(csm: ModuleType) -> None:
    """PR_TITLE + COMMIT_MESSAGES lists commits as '* title', bodies unindented."""
    out = csm.compose(pr(), MANY, "PR_TITLE", "COMMIT_MESSAGES")
    assert_that(out).is_equal_to(f"{TITLE}\n\n{LIST_BODY}\n")


def test_pr_title_commit_messages_single_commit_keeps_the_bullet(
    csm: ModuleType,
) -> None:
    """PR_TITLE + COMMIT_MESSAGES with one commit lists its title as a bullet."""
    out = csm.compose(pr(), ONE, "PR_TITLE", "COMMIT_MESSAGES")
    expected = f"{TITLE}\n\n* feat(x): the commit\n\nWhy it exists.\nRefs: #3\n"
    assert_that(out).is_equal_to(expected)


def test_commit_or_pr_title_single_commit_uses_the_commit(csm: ModuleType) -> None:
    """COMMIT_OR_PR_TITLE + COMMIT_MESSAGES, one commit: its title and body."""
    page = pr(title="ignored title")
    out = csm.compose(page, ONE, "COMMIT_OR_PR_TITLE", "COMMIT_MESSAGES")
    expected = "feat(x): the commit (#7)\n\nWhy it exists.\nRefs: #3\n"
    assert_that(out).is_equal_to(expected)


def test_commit_or_pr_title_many_commits_uses_the_pr_title(csm: ModuleType) -> None:
    """COMMIT_OR_PR_TITLE with several commits: the PR title and the bullet list."""
    out = csm.compose(pr(), MANY, "COMMIT_OR_PR_TITLE", "COMMIT_MESSAGES")
    assert_that(out).is_equal_to(f"{TITLE}\n\n{LIST_BODY}\n")


def test_commit_or_pr_title_blank_and_pr_body(csm: ModuleType) -> None:
    """COMMIT_OR_PR_TITLE takes the single commit's title with BLANK or PR_BODY."""
    blank = csm.compose(pr(), ONE, "COMMIT_OR_PR_TITLE", "BLANK")
    page = pr(body="Described.")
    body = csm.compose(page, ONE, "COMMIT_OR_PR_TITLE", "PR_BODY")
    assert_that(blank).is_equal_to("feat(x): the commit (#7)\n")
    assert_that(body).is_equal_to("feat(x): the commit (#7)\n\nDescribed.\n")


def test_merge_commits_do_not_count_or_contribute(csm: ModuleType) -> None:
    """A merge commit is neither listed nor counted toward 'a single commit'."""
    commits = [*ONE, commit("Merge branch 'main' into x", parents=2)]
    out = csm.compose(pr(), commits, "COMMIT_OR_PR_TITLE", "COMMIT_MESSAGES")
    assert_that(out).starts_with("feat(x): the commit (#7)")
    assert_that(out).does_not_contain("Merge branch")


def test_commit_with_crlf_and_no_body_is_just_its_bullet(csm: ModuleType) -> None:
    """CRLF line endings are normalised and a bodiless commit is a bare bullet."""
    commits = [commit("a: one\r\n\r\nbody\r\n"), commit("b: two\r\n")]
    out = csm.compose(pr(), commits, "PR_TITLE", "COMMIT_MESSAGES")
    assert_that(out).is_equal_to(f"{TITLE}\n\n* a: one\n\nbody\n\n* b: two\n")


def test_pr_body_prose_is_wrapped_like_github(csm: ModuleType) -> None:
    """A long prose line wraps at 72 columns, so commitlint sees GitHub's lines."""
    out = csm.compose(pr(body=LONG_LINE), [], "PR_TITLE", "PR_BODY")
    lines = out.splitlines()[2:]
    assert_that(lines).is_length(3)
    assert_that(max(len(line) for line in lines)).is_less_than_or_equal_to(72)


def test_pr_body_keeps_unbreakable_words_fenced_code_and_html(
    csm: ModuleType,
) -> None:
    """A long URL, fenced code and an HTML line stay as written."""
    body = f"See {LONG_URL}\n\n```text\n{LONG_LINE}\n```\n\n<!--debug:{LONG_LINE}-->"
    out = csm.compose(pr(body=body), [], "PR_TITLE", "PR_BODY")
    assert_that(out).contains(LONG_URL)
    assert_that(out).contains(f"\n{LONG_LINE}\n")
    assert_that(out).contains(f"<!--debug:{LONG_LINE}-->")


def test_commit_messages_are_not_wrapped(csm: ModuleType) -> None:
    """COMMIT_MESSAGES keeps long commit lines verbatim, as GitHub does."""
    commits = [commit(f"a: one\n\n{LONG_LINE}"), commit("b: two")]
    out = csm.compose(pr(), commits, "PR_TITLE", "COMMIT_MESSAGES")
    assert_that(out).contains(f"\n{LONG_LINE}\n")


def test_resolve_setting_prefers_the_input_then_the_api(csm: ModuleType) -> None:
    """An input wins over the API value; the API value fills an empty input."""
    allowed = csm.TITLE_SETTINGS
    api = "COMMIT_OR_PR_TITLE"
    got = csm.resolve_setting("t", "PR_TITLE", api, allowed)
    assert_that(got).is_equal_to("PR_TITLE")
    got = csm.resolve_setting("t", " ", api, allowed)
    assert_that(got).is_equal_to(api)
    assert_that(csm.resolve_setting("t", "", None, allowed)).is_equal_to("")


def test_resolve_setting_rejects_a_value_github_does_not_define(
    csm: ModuleType,
) -> None:
    """A made-up setting value is an error, from the input or the API."""
    with pytest.raises(csm.ComposeError):
        csm.resolve_setting("t", "PR_BODY", None, csm.TITLE_SETTINGS)
    with pytest.raises(csm.ComposeError):
        csm.resolve_setting("m", "", "SOMETHING", csm.MESSAGE_SETTINGS)


@dataclass
class FakeApi:
    """Answers the three API paths the script reads and records them."""

    repo_doc: Any
    commits: list[dict[str, Any]]
    pull: Any
    paths: list[str] = field(default_factory=list)

    def __call__(self, path: str) -> Any:
        """Serve one path."""
        self.paths.append(path)
        if "/commits" in path:
            return self.commits
        if "/pulls/" in path:
            return self.pull
        if isinstance(self.repo_doc, Exception):
            raise self.repo_doc
        return self.repo_doc


def run_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    """Build the script environment under a temporary directory."""
    return {
        "GITHUB_REPOSITORY": "o/r",
        "PR_NUMBER": "7",
        "MESSAGE_FILE": str(tmp_path / "msg.txt"),
        "GITHUB_OUTPUT": str(tmp_path / "out.txt"),
        **extra,
    }


def outputs(tmp_path: Path) -> dict[str, str]:
    """Read the step outputs the script wrote."""
    lines = (tmp_path / "out.txt").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines)


def written(tmp_path: Path) -> str:
    """Read the message the script wrote."""
    return (tmp_path / "msg.txt").read_text()


def settings(title: str, text: str) -> dict[str, str]:
    """Build a repository document that exposes the squash settings."""
    return {"squash_merge_commit_title": title, "squash_merge_commit_message": text}


def test_run_reads_the_settings_from_the_api(csm: ModuleType, tmp_path: Path) -> None:
    """With the settings in the repository document the full message is written."""
    api = FakeApi(settings("PR_TITLE", "PR_BODY"), [], pr(body="Described."))
    assert_that(csm.run(run_env(tmp_path), api)).is_equal_to(0)
    assert_that(written(tmp_path)).is_equal_to(f"{TITLE}\n\nDescribed.\n")
    assert_that(outputs(tmp_path)).contains_entry({"mode": "full"})
    assert_that(outputs(tmp_path)).contains_entry({"title-setting": "PR_TITLE"})
    assert_that(api.paths).does_not_contain(
        "/repos/o/r/pulls/7/commits?per_page=100&page=1",
    )


def test_run_fetches_commits_only_when_a_setting_needs_them(
    csm: ModuleType, tmp_path: Path
) -> None:
    """COMMIT_MESSAGES and COMMIT_OR_PR_TITLE read the commit list."""
    doc = settings("COMMIT_OR_PR_TITLE", "COMMIT_MESSAGES")
    api = FakeApi(doc, ONE, pr())
    csm.run(run_env(tmp_path), api)
    assert_that(api.paths).contains("/repos/o/r/pulls/7/commits?per_page=100&page=1")
    assert_that(written(tmp_path)).starts_with("feat(x): the commit (#7)")


def test_run_falls_back_to_the_title_when_the_api_hides_the_settings(
    csm: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A repository document without the squash fields gives the title alone."""
    api = FakeApi({"name": "r"}, ONE, pr(body="Never used."))
    assert_that(csm.run(run_env(tmp_path), api)).is_equal_to(0)
    assert_that(written(tmp_path)).is_equal_to(f"{TITLE}\n")
    assert_that(outputs(tmp_path)).contains_entry({"mode": "title-only"})
    assert_that(capsys.readouterr().out).contains("validating the PR title alone")


def test_run_falls_back_when_the_repository_cannot_be_read(
    csm: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failing repository read (403, 404) is the title-only fallback."""
    api = FakeApi(csm.ComposeError("GET /repos/o/r failed: 403"), [], pr())
    assert_that(csm.run(run_env(tmp_path), api)).is_equal_to(0)
    assert_that(outputs(tmp_path)).contains_entry({"mode": "title-only"})
    out = capsys.readouterr().out
    assert_that(out).contains("::warning title=squash settings unreadable")


def test_run_inputs_win_over_the_api_and_fill_what_it_hides(
    csm: ModuleType, tmp_path: Path
) -> None:
    """Both inputs give the full message even when the API returns no settings."""
    api = FakeApi({}, [], pr(body="Described."))
    inputs = {"TITLE_SETTING_INPUT": "PR_TITLE", "MESSAGE_SETTING_INPUT": "PR_BODY"}
    env = run_env(tmp_path, **inputs)
    csm.run(env, api)
    assert_that(outputs(tmp_path)).contains_entry({"mode": "full"})
    assert_that(outputs(tmp_path)).contains_entry({"message-setting": "PR_BODY"})
    assert_that(written(tmp_path)).contains("Described.")


def test_run_with_one_setting_missing_is_title_only(
    csm: ModuleType,
    tmp_path: Path,
) -> None:
    """Only one of the two settings known is not enough to compose a body."""
    api = FakeApi({}, [], pr(body="Described."))
    csm.run(run_env(tmp_path, TITLE_SETTING_INPUT="PR_TITLE"), api)
    assert_that(outputs(tmp_path)).contains_entry({"mode": "title-only"})
    assert_that(written(tmp_path)).is_equal_to(f"{TITLE}\n")


def test_log_lines_never_start_with_a_workflow_command(
    csm: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """Text from the PR is indented in the log, so '::error::' is not a command."""
    csm.log_line("::error::forged\n::add-mask::x")
    lines = capsys.readouterr().out.splitlines()
    assert_that(lines).is_equal_to(["    ::error::forged", "    ::add-mask::x"])


def test_main_requires_the_environment(
    csm: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing PR number is an error, not a crash."""
    for key in ("GITHUB_REPOSITORY", "PR_NUMBER", "MESSAGE_FILE"):
        monkeypatch.delenv(key, raising=False)
    assert_that(csm.main()).is_equal_to(1)
    assert_that(capsys.readouterr().out).contains("GITHUB_REPOSITORY is required")


def test_main_reports_an_unreadable_pull_request(
    csm: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When the PR cannot be read the script fails with one error, no traceback."""
    for key, value in run_env(tmp_path).items():
        monkeypatch.setenv(key, value)

    def refuse(_path: str) -> Any:
        """Fail every read."""
        raise csm.ComposeError("GET /repos/o/r/pulls/7 failed: boom")

    monkeypatch.setattr(csm, "make_fetcher", lambda *_args: refuse)
    assert_that(csm.main()).is_equal_to(1)
    out = capsys.readouterr().out
    assert_that(out).contains("::error title=squash message not composed")


def egress_env(tmp_path: Path, effective: str) -> dict[str, str]:
    """Build an environment that carries the egress allow-list and both presets."""
    return run_env(
        tmp_path,
        EFFECTIVE_ENDPOINTS=effective,
        BASE_ENDPOINTS=MINIMAL,
        PACKAGES_ENDPOINTS=PACKAGES,
    )


def test_missing_endpoints_names_the_hosts_github_packages_adds(
    csm: ModuleType, tmp_path: Path
) -> None:
    """An allow-list that is only github-minimal lacks exactly the image hosts."""
    missing = csm.missing_endpoints(egress_env(tmp_path, MINIMAL))
    image_hosts = ["ghcr.io:443", "pkg-containers.githubusercontent.com:443"]
    assert_that(missing).is_equal_to(image_hosts)


def test_missing_endpoints_is_empty_for_the_packages_preset_or_a_custom_list(
    csm: ModuleType, tmp_path: Path
) -> None:
    """github-packages, or a replace-mode list that names the two hosts, lacks none."""
    assert_that(csm.missing_endpoints(egress_env(tmp_path, PACKAGES))).is_empty()
    custom = "ghcr.io:443 pkg-containers.githubusercontent.com:443 api.github.com:443"
    assert_that(csm.missing_endpoints(egress_env(tmp_path, custom))).is_empty()


def test_missing_endpoints_knows_nothing_without_the_preset_lists(
    csm: ModuleType, tmp_path: Path
) -> None:
    """Without the preset lists in the environment nothing is gated."""
    assert_that(csm.missing_endpoints(run_env(tmp_path))).is_empty()


def test_run_skips_with_a_warning_when_the_egress_cannot_pull_the_image(
    csm: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A github-minimal caller is not broken: warning, skipped, no read, no file."""
    api = FakeApi(settings("PR_TITLE", "BLANK"), [], pr())
    assert_that(csm.run(egress_env(tmp_path, MINIMAL), api)).is_equal_to(0)
    assert_that(outputs(tmp_path)).contains_entry({"mode": "skipped"})
    out = capsys.readouterr().out
    assert_that(out).contains("::warning title=squash message not checked")
    assert_that(out).contains("egress-preset: github-packages")
    assert_that(api.paths).is_empty()
    assert_that((tmp_path / "msg.txt").exists()).is_false()


def test_run_composes_when_the_egress_allows_the_image(
    csm: ModuleType,
    tmp_path: Path,
) -> None:
    """With github-packages in the allow-list the message is composed as usual."""
    api = FakeApi(settings("PR_TITLE", "BLANK"), [], pr())
    assert_that(csm.run(egress_env(tmp_path, PACKAGES), api)).is_equal_to(0)
    assert_that(outputs(tmp_path)).contains_entry({"mode": "full"})

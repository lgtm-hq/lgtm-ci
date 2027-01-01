#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Scan org CI copies and reconcile one backlog issue per normalized cluster.

Reads use GH_READ_TOKEN (or the local gh login). Writes use GH_TOKEN and are
disabled unless --dry-run=false is explicitly supplied. No repository content
is checked out or executed; private source is never persisted or logged.
"""

# Keep the transport, privacy cleanup and issue-transaction policy together.
# pylint: disable=too-many-lines

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml

# Sibling imports also work when the script is loaded by offline test helpers.
HERE = Path(__file__).resolve().parent
for _path in (str(HERE.parent / "lib/github"), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)
from duplication_model import (  # noqa: E402  # pylint: disable=wrong-import-position
    MEMBERS_BEGIN,
    MEMBERS_END,
    MIN_SCRIPT_STATEMENTS,
    NEAR_MISS_COUNT,
    AllowlistError,
    Unit,
    catalog_subsequences,
    clusters,
    excepted,
    file_units,
    load_exceptions,
    near_matches,
    near_misses,
    private_files,
    render,
    render_subsequences,
    safe_text,
    selected,
    units,
)
from duplication_sources import (  # noqa: E402  # pylint: disable=wrong-import-position
    dependency_names,
)
from gh_launcher import (  # noqa: E402  # pylint: disable=wrong-import-position
    launcher,
)

ROOT = Path(__file__).resolve().parents[3]
TARGET = "lgtm-hq/lgtm-ci"
MAX_BLOB = 256 * 1024
# The look-ahead tests the pair at every slash: host/owner/name holds two pairs.
REPOSITORY_NAME = re.compile(r"(?<![\w.-])(?=([\w.-]+/[\w.-]+))")
MEMBER_ROW = re.compile(
    r"`([\w.-]+/[\w.-]+)`: `([^`\r\n]*)`(?: \(job `([^`\r\n]*)`\))?", re.MULTILINE
)
PRIVATE_COUNT = re.compile(r"^- (\d+) files? in private repositories\r?$", re.MULTILINE)
GENERATED_TITLE = re.compile(
    r"refactor\(adoption\): (?:move (.+) into|adopt (.+) from) "
    r"lgtm-ci (\(\d+ repos?\))"
)
INPUT_NAMES = re.compile(r"^Action input names: [^\r\n]*(?:\r?\n|\Z)", re.MULTILINE)
CATALOG_BLOCK = re.compile(
    r"^Existing catalog implementation\(s\):\r?\n\r?\n- `[^`\r\n]*`"
    r"(?:\r?\n- `[^`\r\n]*`)*(?=\r?\n\r?\n|\r?\n?\Z)",
    re.MULTILINE,
)
PUBLIC_EXAMPLE = re.compile(
    r"^Public example from `(?P<repository>[^`\r\n]+)`:[ \t]*\r?\n(?:[ \t]*\r?\n)*"
    r"[ \t]*(?P<fence>`{3,}|~{3,})[^\r\n]*\r?\n"
    # A longer fence also ends the example, but only when no exact one follows.
    r"(?:[\s\S]*?^[ \t]*(?P=fence)[ \t]*\r?$"
    r"|[\s\S]*?^[ \t]*(?P=fence)[`~]+[ \t]*\r?$|[\s\S]*)",
    re.MULTILINE,
)
REOPEN_RECORD = re.compile(
    "".join(
        (
            r"<!-- lgtm-ci:dup-reopen:([a-f0-9]{32}):",
            r"(ready|sending|delivered) -->",
        )
    )
)
REOPEN_EXPLANATION = (
    "The duplication scanner found this copy again on the default branch; "
    "reopening for adoption triage."
)


def positive_integer(value: Any) -> bool:
    """IDs and counts must be positive integers; bool is an int subclass."""
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def json_pages(output: str) -> list[Any]:
    """Decode consecutive gh pagination values without the newer --slurp flag."""
    decoder = json.JSONDecoder()
    remaining = output.strip()
    pages: list[Any] = []
    while remaining:
        page, end = decoder.raw_decode(remaining)
        pages.append(page)
        remaining = remaining[end:].strip()
    if not pages:
        raise RuntimeError("GitHub returned an empty response")
    if any(isinstance(page, dict) and page.get("errors") for page in pages):
        raise RuntimeError("GitHub GraphQL returned errors; refusing a partial scan")
    return pages


class GitHubError(RuntimeError):
    """Transport failure with a status, but no potentially private response text."""

    def __init__(self, read: bool, status: int | None) -> None:
        super().__init__(
            f"GitHub {'read' if read else 'write'} failed (HTTP {status or 'unknown'})"
        )
        self.status = status


class GitHubNotSentError(RuntimeError):
    """The gh executable could not start; no HTTP request could have been sent."""


class GitHub:
    """Small gh JSON transport with separately scoped read and write tokens."""

    def __init__(self) -> None:
        self.skipped: Counter[str] = Counter()
        # Freeze the credential used for both coverage proof and source reads.
        self.source_token = os.environ.get("GH_READ_TOKEN")
        # Identity checks, issue reads and writes must use the same credential.
        self.write_token = os.environ.get("GH_TOKEN")
        self.writer: tuple[int, str] | None = None

    def write_actor(self) -> tuple[int, str]:
        """Resolve the exact authenticated issue writer, failing closed on bad auth."""
        if self.writer is None:
            response = self.api(
                "graphql",
                payload={"query": "query { viewer { databaseId login } }"},
                source=False,
            )
            data = response.get("data") if isinstance(response, dict) else None
            actor = data.get("viewer") if isinstance(data, dict) else None
            if (
                not isinstance(actor, dict)
                or not positive_integer(actor.get("databaseId"))
                or not isinstance(actor.get("login"), str)
                or not re.fullmatch(
                    r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\[bot\])?",
                    actor["login"],
                )
            ):
                raise RuntimeError("invalid authenticated issue writer response")
            self.writer = actor["databaseId"], actor["login"]
        return self.writer

    @property
    def partial(self) -> bool:
        """Known empty repos are harmless; omitted source prevents reconciliation."""
        return sum(self.skipped.values()) > self.skipped["empty repositories"]

    def api(
        self,
        endpoint: str,
        *,
        payload: Any = None,
        read: bool = True,
        source: bool = True,
        all_pages: bool = False,
    ) -> Any:
        """Read pages or send one mutation; never print response error content."""
        if not read:
            self.write_actor()
        env = os.environ.copy()
        if read and source:
            env.pop("GITHUB_TOKEN", None)
            env.pop("GH_TOKEN", None)
            if self.source_token:
                env["GH_TOKEN"] = self.source_token
        elif self.write_token:
            env.pop("GITHUB_TOKEN", None)
            env["GH_TOKEN"] = self.write_token
        args = [endpoint]
        if payload is not None:
            payload = dict(payload)
            method = payload.pop("_method", "POST")
            args += ["--method", method, "--input", "-"]
        else:
            args += ["--paginate"]
        try:
            proc = subprocess.run(
                [launcher(), "api", *args],
                input=json.dumps(payload) if payload is not None else None,
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )
        except (FileNotFoundError, PermissionError):
            raise GitHubNotSentError("GitHub request could not start") from None
        if proc.returncode:
            status = re.search(r"HTTP (\d{3})", proc.stderr or "")
            raise GitHubError(read, int(status[1]) if status else None)
        pages = json_pages(proc.stdout)
        if all_pages:
            return pages
        if payload is None and all(isinstance(page, list) for page in pages):
            return [item for page in pages for item in page]
        if len(pages) != 1:
            raise RuntimeError("GitHub returned inconsistent pagination metadata")
        return pages[0]

    def verify_source_coverage(self, repositories: list[dict[str, Any]]) -> None:
        """Compare actual source grants against independently verified full grants."""
        self.skipped["unverified repository coverage"] += 1
        actual = self.installation_repositories()
        app_id = os.environ.get("DUPLICATION_SCAN_APP_ID", "")
        private_key = os.environ.get("DUPLICATION_SCAN_APP_PRIVATE_KEY", "")
        if not app_id or not private_key:
            raise RuntimeError("source coverage requires the read-only App credentials")
        installation = verify_installation(app_id, private_key)
        # Omitting repositories/repository_ids grants every installed repository.
        # The source token may have been narrowed even if its App covers all repos.
        grant = app_api(
            f"app/installations/{installation['id']}/access_tokens",
            app_id,
            private_key,
            payload={"permissions": {"contents": "read"}},
        )
        if (
            not isinstance(grant, dict)
            or grant.get("repository_selection", "all") != "all"
            or not isinstance(grant.get("token"), str)
            or not grant["token"]
        ):
            raise RuntimeError("invalid full-coverage source App token response")
        if "permissions" in grant:
            require_read_only_contents(grant["permissions"])
        verifier = GitHub()
        verifier.source_token = grant["token"]
        expected = verifier.installation_repositories()
        if (
            actual != expected
            or actual != repository_identities(repositories)
            or any(owner != installation["account"]["id"] for _, _, owner, _ in actual)
        ):
            raise RuntimeError(
                "source grants and all-repository App inventory disagree",
            )
        del self.skipped["unverified repository coverage"]

    def installation_repositories(self) -> set[tuple[int, str, int, str]]:
        """Validate all pages of the repositories granted to this exact token."""
        pages = self.api("installation/repositories?per_page=100", all_pages=True)
        inventory: list[dict[str, Any]] = []
        total: int | None = None
        for page in pages:
            if (
                not isinstance(page, dict)
                or not positive_integer(page.get("total_count"))
                or not isinstance(page.get("repositories"), list)
                or (total is not None and total != page["total_count"])
            ):
                raise RuntimeError(
                    "invalid source installation repository page",
                )
            total = page["total_count"]
            inventory.extend(page["repositories"])
        identities = repository_identities(inventory)
        if len(inventory) != total:
            raise RuntimeError("incomplete source installation repository inventory")
        return identities

    def public_repositories(self, repositories: list[dict[str, Any]]) -> set[str]:
        """Independently recheck publication visibility; unknown origins are private."""
        public: set[str] = set()
        for repository in repositories:
            if repository.get("private") is not False:
                continue
            try:
                identity = repository_identity(repository)
                current = self.api(f"repos/{repository['full_name']}")
                if repository_identity(current) == identity:
                    public.add(repository["full_name"].casefold())
            except (RuntimeError, ValueError, KeyError, TypeError, OSError):
                # Neither transport errors nor malformed metadata can establish
                # public visibility. Never expose their response content.
                continue
        return public

    def files(self, repository: dict[str, Any]) -> dict[str, str]:
        """Pin the default-branch tree, then batch immutable blob reads."""
        name = repository["full_name"]
        branch = quote(repository["default_branch"], safe="")
        try:
            tree = self.api(f"repos/{name}/git/trees/{branch}?recursive=1")
        except GitHubError as error:
            if error.status != 409 or repository.get("size") != 0:
                raise
            self.skipped["empty repositories"] += 1
            return {}
        if not isinstance(tree, dict):
            raise RuntimeError("GitHub tree unavailable; refusing a partial inventory")
        if tree.get("truncated"):
            raise RuntimeError("truncated tree; refusing a partial inventory")
        blobs = (item for item in tree["tree"] if item["type"] == "blob")
        inventory = {item["path"]: item for item in blobs}
        pending = {path for path in inventory if selected(path)}
        seen: set[str] = set()
        found: dict[str, str] = {}
        while pending:
            seen.update(pending)
            fetched = self.read_blobs(
                name,
                [inventory[path] for path in sorted(pending)],
            )
            found.update(fetched)
            names = dependency_names(fetched)
            pending = {
                path
                for path in inventory
                if path not in seen
                and any(path == name or path.endswith("/" + name) for name in names)
            }
        return found

    def read_blobs(self, name: str, blobs: list[dict[str, Any]]) -> dict[str, str]:
        """Read a bounded batch of dependencies without executing source."""
        self.skipped["oversized source"] += sum(
            (item.get("size", 0) > MAX_BLOB for item in blobs),
        )
        blobs = [item for item in blobs if item.get("size", 0) <= MAX_BLOB]
        owner, repo = name.split("/")
        found: dict[str, str] = {}
        for start in range(0, len(blobs), 50):
            batch = blobs[start : start + 50]
            fields = " ".join(
                f"f{i}: object(oid: {json.dumps(item['sha'])}) "
                + "{ ... on Blob { text isBinary } }"
                for i, item in enumerate(batch)
            )
            query = (
                f"query {{ repository(owner: {json.dumps(owner)}, "
                f"name: {json.dumps(repo)}) {{ {fields} }} }}"
            )
            data = self.api("graphql", payload={"query": query})
            response = data["data"]["repository"]
            if not isinstance(response, dict):
                raise RuntimeError(
                    "GitHub repository unavailable; refusing a partial inventory",
                )
            for i, item in enumerate(batch):
                blob = response[f"f{i}"]
                if not blob:
                    raise RuntimeError(
                        "GitHub blob unavailable; refusing a partial inventory",
                    )
                if blob["isBinary"] or blob["text"] is None:
                    self.skipped["binary source"] += 1
                    continue
                found[item["path"]] = blob["text"]
        return found


def organization_account(account: Any) -> bool:
    """Recognize verified lgtm-hq organization ownership with a numeric ID."""
    return (
        isinstance(account, dict)
        and positive_integer(account.get("id"))
        and isinstance(account.get("login"), str)
        and account["login"].casefold() == "lgtm-hq"
        and account.get("type") == "Organization"
    )


def repository_identity(repo: Any) -> tuple[int, str, int, str]:
    """Validate identity, ownership and the exact flags used to select sources."""
    if (
        not isinstance(repo, dict)
        or not positive_integer(repo.get("id"))
        or not isinstance(repo.get("full_name"), str)
        or not re.fullmatch(r"lgtm-hq/[\w.-]+", repo["full_name"], re.IGNORECASE)
    ):
        raise RuntimeError("invalid source organization repository identity")
    if not organization_account(repo.get("owner")):
        raise RuntimeError("invalid source organization repository owner")
    if not all(
        isinstance(repo.get(flag, default), bool)
        for flag, default in (("private", None), ("archived", None), ("fork", False))
    ):
        raise RuntimeError("invalid source organization repository flags")
    visibility = repo.get("visibility", "private" if repo["private"] else "public")
    if visibility not in ("public", "private", "internal") or (
        (visibility == "public") == repo["private"]
    ):
        raise RuntimeError("invalid source organization repository visibility")
    if not isinstance(repo.get("default_branch"), str) or not repo["default_branch"]:
        raise RuntimeError("invalid source organization repository default branch")
    return repo["id"], repo["full_name"].casefold(), repo["owner"]["id"], visibility


def repository_identities(
    repositories: list[dict[str, Any]],
) -> set[tuple[int, str, int, str]]:
    """Reject duplicate IDs/names and inconsistent organization ownership."""
    identities: set[tuple[int, str, int, str]] = set()
    names: set[str] = set()
    identifiers: set[int] = set()
    owners: set[int] = set()
    for repo in repositories:
        identifier, name, owner, visibility = repository_identity(repo)
        if identifier in identifiers or name in names:
            raise RuntimeError("duplicate source organization repository metadata")
        identifiers.add(identifier)
        names.add(name)
        owners.add(owner)
        identities.add((identifier, name, owner, visibility))
    if len(owners) != 1:
        raise RuntimeError("unverified source organization ownership")
    return identities


def references(root: Path) -> list[Unit]:
    """Use catalog entry points and their directly referenced script bodies."""
    catalog = yaml.safe_load((root / "catalog/catalog.yml").read_text())
    if not isinstance(catalog, dict) or not isinstance(catalog.get("entries"), list):
        raise ValueError("catalog requires an entries list")
    files = {
        str(path.relative_to(root)): path.read_text()
        for base in ("scripts", ".github/actions")
        for path in (root / base).rglob("*")
        if path.is_file() and selected(str(path.relative_to(root)))
    }
    entrypoints: list[tuple[str, str]] = []
    for entry in catalog["entries"]:
        entry_id = entry["id"]
        path = (
            f".github/workflows/{entry_id}.yml"
            if entry["kind"] == "reusable-workflow"
            else f".github/actions/{entry_id}/action.yml"
        )
        files[path] = (root / path).read_text(encoding="utf-8")
        entrypoints.append((entry_id, path))
    pending = files.copy()
    while pending:
        fetched = {}
        for name in dependency_names(pending):
            for dependency in root.glob(f"**/{name}"):
                relative = str(dependency.relative_to(root))
                if (
                    dependency.is_file()
                    and relative not in files
                    and dependency.stat().st_size <= MAX_BLOB
                ):
                    fetched[relative] = dependency.read_text(encoding="utf-8")
        files.update(fetched)
        pending = fetched
    result: list[Unit] = []
    for entry_id, path in entrypoints:
        # All script bodies are available to resolve nested dependencies. Only
        # entry points and scripts reached by them belong to the reference set.
        result.extend(file_units(TARGET, False, path, files[path], files, entry_id))
        for script, text in files.items():
            if selected(script) and script in files[path]:
                result.extend(file_units(TARGET, False, script, text, files, entry_id))
    return result


def member_section(body: str) -> str:
    """Read only scanner-owned membership, supporting the original body format."""
    start = body.find(MEMBERS_BEGIN)
    end = body.find(MEMBERS_END, start)
    if start >= 0 and end >= 0:
        return body[start : end + len(MEMBERS_END)]
    match = re.search(r"(?m)^Members:\r?\n\r?\n[^\r\n]+(?:\r?\n[^\r\n]+)*", body)
    return match.group() if match else ""


def membership(body: str) -> tuple[str, ...]:
    """Canonical visible member rows exclude snippets and human triage notes."""
    section = member_section(body.replace("\r\n", "\n"))
    rows = (
        line
        for line in section.split("\n")
        if line.startswith("- `") or PRIVATE_COUNT.fullmatch(line)
    )
    return tuple(sorted(rows))


def refreshed_title(existing: str, generated: str, body: str = "") -> str:
    """Keep edited subjects, except when restoring a redacted placeholder."""
    old = GENERATED_TITLE.fullmatch(existing)
    current = GENERATED_TITLE.fullmatch(generated)
    if not existing or (old and (old[1] or old[2]) in title_subjects(body)):
        return generated
    if old and (old[1] or old[2]) == "shared CI logic" and body:
        hidden_catalog = old[2] and not catalog_block(body)
        if PRIVATE_COUNT.search(member_section(body)) or hidden_catalog:
            return generated
    return existing[: old.start(3)] + current[3] if old and current else existing


def catalog_block(body: str) -> re.Match[str] | None:
    """Recognize the generated list between members and the first fenced example."""
    section = member_section(body)
    if not section:
        return None
    start = body.index(section) + len(section)
    example = PUBLIC_EXAMPLE.search(body, start)
    return CATALOG_BLOCK.search(body, start, example.start() if example else len(body))


def refresh_members(existing: str, generated: str) -> str:
    """Refresh members and restore a verified catalog block after redaction."""
    old, new = member_section(existing), member_section(generated)
    catalog = catalog_block(generated)
    if catalog and not catalog_block(existing):
        new += "\n\n" + catalog.group()
    if old:
        return existing.replace(old, new, 1)
    return existing.rstrip() + "\n\n" + new + "\n"


def refresh_public_source(
    existing: str, generated: str, public_repositories: set[str] | None = None
) -> str:
    """Retain historical source only when its origin is still publicly rendered."""
    # Recognize the original generated format, including web-edited CRLF and
    # fences longer than source backtick runs. Leave surrounding human text alone.
    examples = list(PUBLIC_EXAMPLE.finditer(generated))
    new = examples[0] if examples else None
    public = {
        name.casefold()
        for name in (
            public_repositories
            if public_repositories is not None
            else {example["repository"] for example in examples}
        )
    }
    # Input names came from the same public example and need the same recheck.
    current_inputs = INPUT_NAMES.search(generated[: new.start()] if new else "")
    replacement_inputs = current_inputs.group() if current_inputs else ""
    pieces: list[str] = []
    cursor = 0
    verified = False
    for old in PUBLIC_EXAMPLE.finditer(existing):
        prefix = existing[cursor : old.start()]
        verified = old["repository"].casefold() in public
        if verified:
            pieces.extend((prefix, old.group()))
        else:
            pieces.append(INPUT_NAMES.sub(lambda _: replacement_inputs, prefix))
            pieces.append(new.group() if new else "")
        cursor = old.end()
    # An input note after a verified example can be a maintainer's own text.
    tail = existing[cursor:]
    pieces.append(tail if verified else INPUT_NAMES.sub("", tail))
    return "".join(pieces)


def marker_lines(body: str) -> Iterator[tuple[int, str]]:
    """Yield unfenced lines and offsets so scanner records can be edited safely."""
    fence = ""
    offset = 0
    for raw in body.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        boundary = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if boundary:
            run = boundary[1]
            if not fence:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence):
                fence = ""
        elif not fence:
            yield offset, line
        offset += len(raw)


def has_marker(body: str, marker: str) -> bool:
    """Recognize standalone identity markers outside Markdown code fences."""
    return any(line == marker for _, line in marker_lines(body))


def reopen_record(body: str) -> tuple[str, str] | None:
    """Read at most one persistent transaction, rejecting malformed records."""
    records = [
        REOPEN_RECORD.fullmatch(line)
        for _, line in marker_lines(body)
        if line.startswith("<!-- lgtm-ci:dup-reopen:")
    ]
    if len(records) > 1 or (records and records[0] is None):
        raise RuntimeError("invalid duplication reopen recovery record")
    if not records:
        return None
    record = records[0]
    assert record is not None
    return record[1], record[2]


def with_reopen_record(body: str, transaction: str, state: str) -> str:
    """Replace the single scanner receipt, preserving human text and examples."""
    marker = f"<!-- lgtm-ci:dup-reopen:{transaction}:{state} -->"
    for offset, line in marker_lines(body):
        if REOPEN_RECORD.fullmatch(line):
            return body[:offset] + marker + body[offset + len(line) :]
    for offset, line in marker_lines(body):
        if re.fullmatch(r"<!-- lgtm-ci:dup-scan:[a-f0-9]{24} -->", line):
            end = offset + len(line)
            newline = "\r\n" if "\r\n" in body else "\n"
            return body[:end] + newline + marker + body[end:]
    raise RuntimeError("missing duplication identity for reopen record")


def valid_comment(comment: Any) -> bool:
    """Malformed comment reads or POST receipts cannot establish delivery."""
    return (
        isinstance(comment, dict)
        and positive_integer(comment.get("id"))
        and isinstance(comment.get("body"), str)
        and isinstance(comment.get("user"), dict)
        and positive_integer(comment["user"].get("id"))
        and isinstance(comment["user"].get("login"), str)
        and bool(comment["user"]["login"])
        and isinstance(comment["user"].get("type"), str)
    )


def reconcile_explanation(api: GitHub, issue: dict[str, Any]) -> None:
    """Recover a reopen independently of membership; never retry an uncertain POST."""
    record = reopen_record(issue.get("body") or "")
    if record is None or record[1] == "delivered":
        return
    transaction, state = record
    actor_id, actor_login = api.write_actor()
    actor_type = "Bot" if actor_login.endswith("[bot]") else "User"
    endpoint = f"repos/{TARGET}/issues/{issue['number']}"
    explanation = "\n\n".join(
        (REOPEN_EXPLANATION, f"<!-- lgtm-ci:dup-reopen-comment:{transaction} -->"),
    )

    def delivered(comment: dict[str, Any]) -> bool:
        """Tell whether ``comment`` is the explanation this actor posted."""
        return bool(
            comment["user"]["id"] == actor_id
            and comment["user"]["login"] == actor_login
            and comment["user"]["type"] == actor_type
            and comment["body"] == explanation
        )

    def persist(next_state: str) -> None:
        """Record ``next_state`` of the reopen transaction in the issue body."""
        body = with_reopen_record(issue["body"], transaction, next_state)
        api.api(endpoint, read=False, payload={"_method": "PATCH", "body": body})
        issue["body"] = body

    pages = api.api(endpoint + "/comments?per_page=100", source=False, all_pages=True)
    if (
        not isinstance(pages, list)
        or not pages
        or any(not isinstance(page, list) for page in pages)
        or any(not valid_comment(comment) for page in pages for comment in page)
    ):
        raise RuntimeError("invalid duplication reopen comment lookup")
    if any(delivered(comment) for page in pages for comment in page):
        persist("delivered")
        return
    if state == "sending":
        raise RuntimeError(
            "duplication reopen explanation delivery is uncertain; "
            "recovery record retained, refusing to post again"
        )
    # Write ahead: interruption at any point after this PATCH leaves an uncertain
    # attempt. Absence from a later listing alone is never proof of rejection.
    persist("sending")
    try:
        response = api.api(
            endpoint + "/comments",
            read=False,
            payload={"body": explanation},
        )
    except GitHubNotSentError:
        persist("ready")
        raise
    except (RuntimeError, ValueError, OSError, TypeError) as error:
        raise RuntimeError("uncertain reopen POST; recovery retained") from error
    if not valid_comment(response) or not delivered(response):
        raise RuntimeError("uncertain reopen POST response; recovery record retained")
    persist("delivered")


def reconcile_pending_explanations(
    api: GitHub, issues: list[dict[str, Any]], *, dry_run: bool
) -> Counter[str]:
    """Finish pending reopens even when the cluster is unchanged or absent."""
    counts: Counter[str] = Counter()
    rejected_markers = {
        line
        for issue in issues
        if issue.get("state") == "closed" and issue.get("state_reason") == "not_planned"
        for _, line in marker_lines(issue.get("body") or "")
        if re.fullmatch(r"<!-- lgtm-ci:dup-scan:[a-f0-9]{24} -->", line)
    }
    for issue in issues:
        if issue.get("state") != "open":
            continue
        markers = {
            line
            for _, line in marker_lines(issue.get("body") or "")
            if re.fullmatch(r"<!-- lgtm-ci:dup-scan:[a-f0-9]{24} -->", line)
        }
        if not markers or markers & rejected_markers:
            continue
        record = reopen_record(issue.get("body") or "")
        if record is None or record[1] == "delivered":
            continue
        counts["explanations"] += 1
        if not dry_run:
            reconcile_explanation(api, issue)
    return counts


def redact_members(section: str, public: set[str]) -> str:
    """Fold previously named files into the existing count without losing history."""
    hidden = set()
    previous = 0
    kept = []
    newline = "\r\n" if "\r\n" in section else "\n"
    owners = {name.partition("/")[0] for name in public | {TARGET}}
    owners.update(
        row[1].casefold().partition("/")[0] for row in MEMBER_ROW.finditer(section)
    )
    for line in section.replace("\r\n", "\n").split("\n"):
        row = MEMBER_ROW.search(line)
        count = PRIVATE_COUNT.fullmatch(line)
        if row and row[1].casefold() not in public:
            hidden.add((row[1].casefold(), row[2]))
        elif any(
            name.partition("/")[0] in owners and name not in public
            for name in REPOSITORY_NAME.findall(line.casefold())
        ):
            # A handwritten row may have no usable file path for deduplication.
            hidden.add((line, ""))
        elif count:
            previous += int(count[1])
        else:
            kept.append(line)
    if not hidden:
        return section
    position = -1 if section.endswith(MEMBERS_END) else len(kept)
    kept.insert(position, private_files(previous + len(hidden)))
    return newline.join(kept)


def redact_historical_body(
    existing: str,
    public_repositories: set[str],
    generated: str,
) -> str:
    """Retain only verified public examples, catalog references and member rows."""
    catalog = catalog_block(existing)
    if catalog and TARGET not in public_repositories:
        existing = existing[: catalog.start()] + existing[catalog.end() :]
    refreshed = refresh_public_source(existing, generated, public_repositories)
    section = member_section(refreshed)
    if section:
        refreshed = refreshed.replace(
            section, redact_members(section, public_repositories), 1
        )
    return refreshed


def title_subjects(body: str) -> set[str]:
    """Recognize generated subjects before their backing rows are replaced."""
    subjects = set()
    for row in MEMBER_ROW.finditer(member_section(body)):
        subjects.add(Path(row[2]).stem)
        if row[3]:
            subjects.add(row[3])
    catalog = catalog_block(body)
    if catalog:
        subjects.update(re.findall(r"^- `([^`\r\n]*)`", catalog.group(), re.MULTILINE))
    return subjects


def redact_historical_title(title: str, body: str) -> str:
    """Keep generated subjects only when backed by the sanitized public rows."""
    match = GENERATED_TITLE.fullmatch(title)
    if not match:
        return title
    if (match[1] or match[2]) in title_subjects(body):
        return title
    start, end = match.span(1 if match[1] else 2)
    return title[:start] + "shared CI logic" + title[end:]


def privacy_changes(
    issue: dict[str, Any], public: set[str], generated: dict[str, str]
) -> dict[str, str]:
    """Prepare a single safe update for a scanner-owned issue, even if closed."""
    existing = issue.get("body") or ""
    markers = re.findall(r"<!-- lgtm-ci:dup-scan:[a-f0-9]{24} -->", existing)
    marker = next((item for item in markers if has_marker(existing, item)), "")
    if not marker:
        return {}
    refreshed = redact_historical_body(existing, public, generated.get(marker, ""))
    title = issue.get("title") or ""
    changes = {}
    if refreshed != existing:
        changes["body"] = refreshed
    if (
        PRIVATE_COUNT.search(member_section(refreshed))
        or (TARGET not in public and catalog_block(existing))
        or any(
            example["repository"].casefold() not in public
            for example in PUBLIC_EXAMPLE.finditer(existing)
        )
    ):
        safe_title = redact_historical_title(title, refreshed)
        if title != safe_title:
            changes["title"] = safe_title
    return changes


def read_historical_issues(api: GitHub) -> list[dict[str, Any]]:
    """Finish every historical page before checking publication visibility."""
    # Listing avoids search-index delays and includes open/closed issues.
    issues = api.api(f"repos/{TARGET}/issues?state=all&per_page=100", source=False)
    return [issue for issue in issues if "pull_request" not in issue]


# pylint: disable-next=too-many-arguments
def historical_issues(
    api: GitHub,
    findings: list[tuple[str, str, str]],
    *,
    public_repositories: set[str] | None,
    dry_run: bool,
    issues: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], Counter[str]]:
    """Read every issue page and apply visibility-based cleanup before matching."""
    counts: Counter[str] = Counter()
    if public_repositories is None and api.partial:
        return [], counts
    if issues is None:
        issues = read_historical_issues(api)
    if public_repositories is None:
        return issues, counts
    public = {safe_text(repo).casefold() for repo in public_repositories}
    generated = {}
    for fingerprint, _, body in findings:
        generated[f"<!-- lgtm-ci:dup-scan:{fingerprint} -->"] = body
    for issue in issues:
        changes = privacy_changes(issue, public, generated)
        if not changes:
            continue
        counts["redacted"] += 1
        if not dry_run:
            api.api(
                f"repos/{TARGET}/issues/{issue['number']}",
                read=False,
                payload={"_method": "PATCH", **changes},
            )
        # Reconciliation should reason from the sanitized text in both modes.
        issue.update(changes)
    return issues, counts


def cleanup_failed_scan(
    api: GitHub,
    repositories: list[dict[str, Any]],
    *,
    dry_run: bool,
) -> None:
    """Refresh visibility after historical reads even when source scanning fails."""
    issues = read_historical_issues(api)
    historical_issues(
        api,
        [],
        public_repositories=api.public_repositories(repositories),
        dry_run=dry_run,
        issues=issues,
    )


def publication_units(items: list[Unit], public: set[str]) -> list[Unit]:
    """Apply a fresh visibility snapshot without changing matching identities."""
    return [
        replace(
            unit,
            private=unit.private is not False
            or unit.repository.casefold() not in public,
        )
        for unit in items
    ]


def publication_findings(
    grouped: list[tuple[list[Unit], list[Unit], float]],
    public: set[str],
    threshold: float,
) -> list[tuple[str, str, str]]:
    """Re-render generated titles, job/input names and examples at publication."""
    return [
        (
            members[0].fingerprint,
            *render(
                (
                    publication_units(members, public),
                    publication_units(refs, public),
                    score,
                ),
                threshold,
            ),
        )
        for members, refs, score in grouped
    ]


# Keep coverage and create/update/reopen policy together to review mutations.
# pylint: disable-next=too-many-locals,too-many-branches,too-many-arguments
def reconcile(  # pylint: disable=too-many-statements
    api: GitHub,
    findings: list[tuple[str, str, str]],
    *,
    dry_run: bool,
    cap: int,
    decisions: dict[str, str] | None = None,
    public_repositories: set[str] | None = None,
    issues: list[dict[str, Any]] | None = None,
) -> Counter[str]:
    """Search open AND closed issues; apply the create/update/closure policy."""
    if not dry_run:
        api.write_actor()
    issues, counts = historical_issues(
        api,
        findings,
        public_repositories=public_repositories,
        dry_run=dry_run,
        issues=issues,
    )
    if api.partial:
        if decisions is not None:
            decisions.update((fingerprint, "blocked") for fingerprint, _, _ in findings)
        counts["blocked"] = len(findings)
        return counts
    for fingerprint, title, body in findings:
        marker = f"<!-- lgtm-ci:dup-scan:{fingerprint} -->"
        bodies = ((issue, issue.get("body") or "") for issue in issues)
        matches = [issue for issue, text in bodies if has_marker(text, marker)]
        # A rejected candidate always wins over an accidental duplicate issue.
        rejected = any(
            issue.get("state_reason") == "not_planned" and issue["state"] == "closed"
            for issue in matches
        )
        issue = next(
            (item for item in matches if item["state"] == "open"),
            matches[0] if matches else None,
        )
        action = "unchanged"
        if rejected:
            action = "suppressed"
        elif issue is None:
            action = "created" if counts["created"] < cap else "deferred"
        elif issue["state"] == "closed":
            completed = issue.get("state_reason") == "completed"
            action = "reopened" if completed else "suppressed"
        else:
            existing_body = issue.get("body") or ""
            existing_title = issue.get("title", "")
            refreshed_source = refresh_public_source(
                existing_body,
                body,
                public_repositories,
            )
            if (
                membership(existing_body) != membership(body)
                or refreshed_title(existing_title, title, existing_body)
                != existing_title
                or refreshed_source != existing_body
            ):
                action = "updated"
        counts[action] += 1
        if decisions is not None:
            decisions[fingerprint] = action
        # Privacy cleanup applies to every match, including rejected/otherwise
        # suppressed closures and accidental duplicates. Only the active issue
        # may receive membership/title/state changes through the policy below.
        for matched in matches:
            if matched is issue and action in {"updated", "reopened"}:
                continue
            existing = matched.get("body") or ""
            refreshed = refresh_public_source(existing, body, public_repositories)
            if refreshed != existing:
                counts["redacted"] += 1
                if not dry_run:
                    api.api(
                        f"repos/{TARGET}/issues/{matched['number']}",
                        read=False,
                        payload={"_method": "PATCH", "body": refreshed},
                    )
                    matched["body"] = refreshed
        if dry_run or action in {"unchanged", "suppressed", "deferred"}:
            continue
        if action == "created":
            api.api(
                f"repos/{TARGET}/issues",
                read=False,
                payload={
                    "title": title,
                    "body": body,
                    "labels": ["ci", "needs-triage"],
                },
            )
        else:
            assert issue is not None
            endpoint = f"repos/{TARGET}/issues/{issue['number']}"
            public_body = refresh_public_source(
                issue.get("body") or "",
                body,
                public_repositories,
            )
            payload = {
                "_method": "PATCH",
                "title": refreshed_title(issue.get("title", ""), title, public_body),
                "body": refresh_members(public_body, body),
            }
            if action == "reopened":
                payload["state"] = "open"
                record = reopen_record(payload["body"])
                if record is None or record[1] == "delivered":
                    record = uuid.uuid4().hex, "ready"
                payload["body"] = with_reopen_record(payload["body"], *record)
            api.api(endpoint, read=False, payload=payload)
            issue.update(
                {key: value for key, value in payload.items() if key != "_method"},
            )
    counts.update(reconcile_pending_explanations(api, issues, dry_run=dry_run))
    return counts


def encoded(value: bytes) -> bytes:
    """Encode one JWT component without padding."""
    return base64.urlsafe_b64encode(value).rstrip(b"=")


def app_api(
    endpoint: str,
    app_id: str,
    private_key: str,
    *,
    payload: dict[str, Any] | None = None,
) -> Any:
    """Authenticate App metadata/token requests without logging credential material."""
    now = int(time.time())
    header = encoded(b'{"alg":"RS256","typ":"JWT"}')
    claims = encoded(
        json.dumps({"iat": now - 60, "exp": now + 300, "iss": app_id}).encode(),
    )
    message = header + b"." + claims
    with tempfile.NamedTemporaryFile() as key:
        key.write(private_key.encode())
        key.flush()
        signature = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", key.name],
            input=message,
            capture_output=True,
            check=False,
        )
    if signature.returncode:
        raise RuntimeError("could not sign the source App JWT")
    env = os.environ.copy()
    env.pop("GITHUB_TOKEN", None)
    env["GH_TOKEN"] = (message + b"." + encoded(signature.stdout)).decode()
    args = [
        launcher(),
        "api",
        endpoint,
        "--header",
        "Authorization: Bearer " + env["GH_TOKEN"],
    ]
    if payload is not None:
        args += ["--method", "POST", "--input", "-"]
    response = subprocess.run(
        args,
        input=json.dumps(payload) if payload is not None else None,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    if response.returncode:
        raise RuntimeError("source App request failed")
    try:
        return json.loads(response.stdout)
    except json.JSONDecodeError:
        raise RuntimeError("invalid source App response") from None


class AppConfigurationError(RuntimeError):
    """A fixed diagnostic about required App settings, safe to print."""


def verify_installation(app_id: str, private_key: str) -> dict[str, Any]:
    """Verify the organization's all-repository, read-only App installation."""
    installation = app_api("orgs/lgtm-hq/installation", app_id, private_key)
    if (
        not isinstance(installation, dict)
        or not positive_integer(installation.get("id"))
        or not organization_account(installation.get("account"))
        or installation.get("suspended_at") is not None
    ):
        raise AppConfigurationError("invalid source App installation response")
    if installation.get("repository_selection") != "all":
        raise AppConfigurationError(
            "source App must be installed on all organization repositories",
        )
    require_read_only_contents(installation.get("permissions"))
    return installation


def require_read_only_contents(permissions: Any) -> None:
    """Reject malformed grants and every permission exceeding read access."""
    if not isinstance(permissions, dict) or any(
        not isinstance(name, str) or not name or level != "read"
        for name, level in permissions.items()
    ):
        raise AppConfigurationError(
            "source App permissions must be a read-only mapping"
        )
    if permissions.get("contents") != "read":
        raise AppConfigurationError("source App must have Contents: read")


def check_readiness() -> int:
    """Publish readiness without failing when setup prerequisites are absent."""
    app_id = os.environ.get("DUPLICATION_SCAN_APP_ID", "")
    private_key = os.environ.get("DUPLICATION_SCAN_APP_PRIVATE_KEY", "")
    ready = bool(
        app_id and private_key and (ROOT / "catalog/local-exceptions.yml").is_file(),
    )
    if ready:
        load_exceptions(ROOT / "catalog/local-exceptions.yml")
        verify_installation(app_id, private_key)
    else:
        print(
            "Duplication scan skipped: source App secrets or allowlist absent.",
        )
    result = f"ready={str(ready).lower()}\n"
    if os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(result)
    else:
        print(result, end="")
    return 0


# The CLI composes inventory, matching and reporting without persisting source.
# pylint: disable-next=too-many-locals,too-many-branches,too-many-statements
def main() -> int:
    """Scan without writes by default and emit only public-safe Markdown."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check-readiness",
        action="store_true",
        help="CI prerequisite check only",
    )
    parser.add_argument("--dry-run", choices=("true", "false"), default="true")
    parser.add_argument("--threshold", type=float, default=0.8)
    parser.add_argument("--max-new-issues", type=int, default=5)
    parser.add_argument(
        "--min-script-statements",
        type=int,
        default=MIN_SCRIPT_STATEMENTS,
        help="operative commands a script needs to qualify an issue (0 disables)",
    )
    parser.add_argument(
        "--near-misses",
        type=int,
        default=NEAR_MISS_COUNT,
        help="report this many top public scores below --threshold (0 disables)",
    )
    parser.add_argument(
        "--exceptions",
        type=Path,
        default=ROOT / "catalog/local-exceptions.yml",
    )
    parser.add_argument(
        "--allow-missing-exceptions",
        action="store_true",
        help="provisional dry-run only, while #1236 is unmerged",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="public-safe Markdown output (also printed)",
    )
    args = parser.parse_args()
    if args.check_readiness:
        return check_readiness()
    dry_run = args.dry_run == "true"
    if not 0 < args.threshold <= 1 or not 0 <= args.max_new_issues <= 5:
        parser.error("threshold must be in (0, 1]; max-new-issues must be in [0, 5]")
    if not 0 <= args.min_script_statements <= 50 or not 0 <= args.near_misses <= 50:
        parser.error(
            "min-script-statements and near-misses must be in [0, 50]",
        )
    if args.allow_missing_exceptions and not dry_run:
        parser.error("--allow-missing-exceptions is only allowed in dry-run mode")
    if not dry_run and not os.environ.get("GH_TOKEN"):
        parser.error("live reporting requires the repository-scoped GH_TOKEN")
    provisional = not args.exceptions.exists() and args.allow_missing_exceptions
    exceptions = [] if provisional else load_exceptions(args.exceptions)
    api = GitHub()
    # Auth failures must precede even the privacy-cleanup failure paths below.
    if not dry_run:
        api.write_actor()
    try:
        repos = api.api("orgs/lgtm-hq/repos?type=all&per_page=100")
        malformed = not isinstance(repos, list)
        if malformed or any(not isinstance(repo, dict) for repo in repos):
            raise RuntimeError("invalid organization repository inventory")
    except (RuntimeError, ValueError, KeyError, TypeError, OSError):
        # No visibility is verified when enumeration fails. Independently redact
        # history without running ordinary reconciliation, then preserve the
        # original scan failure even if the issue transport also fails.
        try:
            historical_issues(api, [], public_repositories=set(), dry_run=dry_run)
        # Cleanup must not replace the scan failure, even for unexpected errors.
        # pylint: disable-next=broad-exception-caught
        except Exception:
            print("WARNING: historical privacy cleanup failed", file=sys.stderr)
        raise
    try:
        api.verify_source_coverage(repos)
    except (RuntimeError, ValueError, KeyError, TypeError, OSError):
        cleanup_failed_scan(api, repos, dry_run=dry_run)
        raise
    consumers: list[Unit] = []
    scanned: list[str] = []
    for repo in sorted(repos, key=lambda item: item["full_name"].lower()):
        if repo["archived"] or repo.get("fork") or repo["full_name"].lower() == TARGET:
            continue
        try:
            files = api.files(repo)
        except (RuntimeError, ValueError, KeyError, TypeError, OSError):
            # Source inventory errors block reconciliation. Recheck visibility
            # independently, sanitize historical issues, then fail the scan.
            cleanup_failed_scan(api, repos, dry_run=dry_run)
            raise
        found = units(
            repo["full_name"],
            repo.get("private") is not False,
            files,
            skipped=api.skipped,
        )
        consumers.extend(unit for unit in found if not excepted(unit, exceptions))
        scanned.append(repo["full_name"])
    catalog = references(ROOT)
    grouped = clusters(consumers, catalog, args.threshold, args.min_script_statements)
    issues = read_historical_issues(api)
    # Complete source/clustering/history work before the final issue visibility
    # check. No further historical lookup may reuse this publication snapshot.
    public = api.public_repositories(repos)
    findings = publication_findings(grouped, public, args.threshold)
    decisions: dict[str, str] = {}
    counts = reconcile(
        api,
        findings,
        dry_run=dry_run,
        cap=args.max_new_issues,
        decisions=decisions,
        public_repositories=public,
        issues=issues,
    )
    # Issue writes may have taken time. Independently rebuild every report input
    # immediately before publishing, and never restore visibility lost this run.
    # GitHub cannot make visibility checks and publication atomic; keep the gap
    # to local rendering only and fail closed on unknown metadata.
    public &= api.public_repositories(repos)
    findings = publication_findings(grouped, public, args.threshold)
    suggestions = near_matches(
        publication_units(consumers, public),
        publication_units(catalog, public),
        args.threshold,
        args.min_script_statements,
    )
    misses = near_misses(
        publication_units(consumers, public),
        publication_units(catalog, public),
        args.threshold,
        args.near_misses,
        args.min_script_statements,
    )
    # Report-only candidates are computed after reconciliation and never enter
    # findings/reconcile, including when live issue reporting is enabled.
    subsequences = catalog_subsequences(
        publication_units(consumers, public),
        publication_units(catalog, public),
    )
    private_count = sum(repo.casefold() not in public for repo in scanned)
    public_scanned = (repo for repo in scanned if repo.casefold() in public)
    lines = [
        "# Cross-repository CI duplication scan",
        "",
        f"Mode: {'dry-run' if dry_run else 'live'}. Near-match Jaccard threshold: "
        f"{args.threshold:.3f}. Automatic issues require exact normalized structure; "
        f"scripts also need at least {args.min_script_statements} operative "
        "commands.",
        f"Scanned {len(scanned)} repositories; {len(consumers)} units; "
        f"{len(findings)} qualifying clusters.",
        "",
        "Public repositories: "
        + ", ".join(f"`{safe_text(repo)}`" for repo in public_scanned)
        + ".",
        f"Private repositories: {private_count} (includes unverified visibility). "
        "Only file counts are shown for these repositories.",
        "",
        "Issue actions"
        + (" (would perform)" if dry_run else "")
        + ": "
        + json.dumps(dict(sorted(counts.items())))
        + ".",
        "",
    ]
    skipped = {reason: count for reason, count in sorted(api.skipped.items()) if count}
    if skipped:
        lines += ["Skipped: " + json.dumps(skipped) + ".", ""]
        if api.partial:
            lines += [
                "Partial scan: omitted source; cluster reconciliation is blocked. "
                "Only independent privacy redactions are permitted.",
                "",
            ]
    if provisional:
        lines += [
            "Provisional: #1236 allowlist is absent; exceptions have NOT been applied. "
            "Live reporting is blocked.",
            "",
        ]
    for fingerprint, title, body in findings:
        lines += [
            f"## {title}",
            "",
            f"Issue action: {decisions[fingerprint]}.",
            "",
            body,
        ]
    lines += render_subsequences(subsequences)
    if suggestions:
        lines += ["## Public near matches (manual review only; no issues)", ""]
        for left, right, score in suggestions:
            lines += [
                f"- `{safe_text(left.repository)}`: `{safe_text(left.path)}` and "
                f"`{safe_text(right.repository)}`: `{safe_text(right.path)}`; "
                f"Jaccard {score:.3f}. Differences need inspection."
            ]
    if args.near_misses:
        lines += [
            "",
            f"## Top public near misses below {args.threshold:.3f} "
            "(threshold tuning only; no issues)",
            "",
        ]
        if not misses:
            lines.append("- None: no public pair scored above 0.000.")
        for left, right, score in misses:
            lines.append(
                f"- `{safe_text(left.repository)}`: `{safe_text(left.path)}` and "
                f"`{safe_text(right.repository)}`: `{safe_text(right.path)}`; "
                f"Jaccard {score:.3f}."
            )
    report = "\n".join(lines)
    print(report)
    if args.report:
        args.report.write_text(report + "\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open(
            "a",
            encoding="utf-8",
        ) as handle:
            handle.write(report + "\n")
    return 1 if api.partial and not dry_run else 0


def cli() -> int:
    """Never include raw transport errors, file paths or parser input in logs."""
    try:
        return main()
    except (GitHubError, AllowlistError, AppConfigurationError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(
            "ERROR: duplication scan failed. Check inputs and GitHub access.",
            file=sys.stderr,
        )
        if isinstance(
            error,
            (ValueError, RuntimeError, OSError, yaml.YAMLError, TypeError, KeyError),
        ):
            return 1
        raise SystemExit(1) from None


if __name__ == "__main__":
    raise SystemExit(cli())

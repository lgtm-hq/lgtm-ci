#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Validate the inputs of reusable-sbom-release-upload.yml (#1750).

Imported by sbom_release_plan.py, which also runs it as `check-inputs` before the
artifact download. Every rule here fails closed: a value that is set but holds
nothing usable is an error, never "unset". Standard library only.
"""

import importlib
import os
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
commands = importlib.import_module("workflow_command")
escape_command_data = commands.escape_command_data
network_detail = commands.network_detail

# Names sbom_release_filename() in generate-sbom-release-assets writes, plus the
# .bundle sign-sbom-release-assets writes beside each (release-assets mode).
_JSON_NAMES = "sbom.spdx.json sbom.cyclonedx.json sbom.syft.json"
SBOM_NAMES = tuple(f"{_JSON_NAMES} sbom.cyclonedx.xml sbom.spdx".split())
DEFAULT_EXPECTED = SBOM_NAMES + tuple(f"{name}.bundle" for name in SBOM_NAMES)
NAME_RE = re.compile(r"[A-Za-z0-9._-]+")
ARTIFACT_ID_RE = re.compile(r"[1-9][0-9]{0,15}")
# download-artifact parses the ID with JavaScript parseInt: exact only up to 2^53-1.
MAX_ARTIFACT_ID = 2**53 - 1
DIGEST_LINE_RE = re.compile(r"([0-9a-f]{64})  (\S+)")
# Characters `git check-ref-format` refuses anywhere in a ref name.
REF_FORBIDDEN = frozenset(" ~^:?*[\\")


class CheckError(Exception):
    """One or more checks failed; each message is already printed."""


def shown(text: str) -> str:
    """Render untrusted text so it cannot form a workflow command or a log line."""

    def safe(c: str) -> str:
        """Keep a harmless ASCII character; escape anything else unambiguously."""
        if c.isascii() and (c.isalnum() or c in "._-/+@ "):
            return c
        return f"\\x{ord(c):02x}" if ord(c) <= 0xFF else f"\\u{{{ord(c):x}}}"

    out = "".join(safe(c) for c in text)
    return out if len(out) <= 120 else out[:120] + "..."


def fail(message: str) -> None:
    """Print one error annotation."""
    print(f"::error::{escape_command_data(message)}", file=sys.stderr)


def notice(message: str) -> None:
    """Print a notice annotation and add the same line to the step summary."""
    print(f"::notice::{escape_command_data(message)}", file=sys.stderr)
    summary = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"- {message}\n")


def has_control(text: str) -> bool:
    """Return whether text holds an ASCII control character."""
    return any(ord(c) < 32 or ord(c) == 127 for c in text)


def asset_name(name: str) -> str:
    """Return the name GitHub stores for an uploaded file (gh's sanitizeFileName)."""
    value = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    if value.startswith("."):
        value = "default" + value
    value = re.sub(r"[^A-Za-z0-9_+@-]+", ".", value)
    value = re.sub(r"\.{2,}", ".", value).strip(".")
    if name != value and "." not in value:
        value = "default." + value
    return value


def asset_key(name: str) -> str:
    """Return the key two asset names collide on: stored name, case folded."""
    return asset_name(name).casefold()


def name_problem(name: str) -> str | None:
    """Return why a file name is not acceptable as a release asset, or None."""
    problems = (
        (not name, "is empty"),
        (has_control(name), "contains a control character"),
        ("/" in name or "\\" in name, "contains a path separator"),
        (name.startswith("-"), "starts with '-'"),
        (name.startswith("."), "starts with '.'"),
        (len(name) > 255, "is longer than 255 characters"),
        (not NAME_RE.fullmatch(name), "has a character outside A-Za-z0-9._-"),
        (
            asset_name(name) != name,
            f"is not a canonical release asset name; GitHub would store it as"
            f" '{shown(asset_name(name))}'",
        ),
    )
    return next((why for hit, why in problems if hit), None)


def tag_problem(tag: str) -> str | None:
    """Return why a release tag is refused: git's tag syntax, plus no leading '-'."""
    parts = f"refs/tags/{tag}".split("/")
    problems = (
        (not tag, "is empty"),
        (tag.startswith("-"), "starts with '-' and could be read as a flag"),
        (has_control(tag), "contains a control character"),
        (any(c in REF_FORBIDDEN for c in tag), "contains a space or one of ~^:?*[\\"),
        ("" in parts, "has an empty '/' segment"),
        (any(p.startswith(".") for p in parts), "has a segment starting with '.'"),
        (any(p.endswith(".lock") for p in parts), "has a segment ending in '.lock'"),
        (".." in tag, "contains '..'"),
        ("@{" in tag, "contains '@{'"),
        (tag.endswith("."), "ends with '.'"),
    )
    return next((why for hit, why in problems if hit), None)


def report_duplicates(names: list[str], *, label: str) -> bool:
    """Print one error per group of names that collide as asset names."""
    groups: dict[str, list[str]] = {}
    for name in names:
        groups.setdefault(asset_key(name), []).append(name)
    clashes = [group for group in groups.values() if len(group) > 1]
    for group in clashes:
        listed = ", ".join(f"'{shown(n)}'" for n in group)
        fail(f"{label} names the same release asset more than once: {listed}")
    return bool(clashes)


def partner(name: str) -> str:
    """Return the matching file name for an SBOM or a bundle."""
    return (
        name.removesuffix(".bundle") if name.endswith(".bundle") else f"{name}.bundle"
    )


def expected_names(*, signed: bool = True) -> list[str]:
    """Return the expected-files list (input or default); fail if malformed.

    A digest-mode artifact is unsigned: it holds SBOM files only, no bundles.
    """
    raw = os.environ.get("EXPECTED_FILES", "")
    if "\r" in raw:
        fail("expected-files contains a carriage return; use spaces or newlines")
        raise CheckError
    if raw and not raw.split():
        fail("expected-files is set but names no file; leave it empty for the default")
        raise CheckError
    default = DEFAULT_EXPECTED if signed else SBOM_NAMES
    names = raw.split() if raw else list(default)
    bad = False
    for name in names:
        if problem := name_problem(name):
            fail(f"expected-files entry '{shown(name)}' {problem}")
            bad = True
        elif name not in DEFAULT_EXPECTED:
            fail(f"expected-files entry '{shown(name)}' is outside the SBOM allowlist")
            bad = True
        elif not signed and name.endswith(".bundle"):
            fail(f"expected-files entry '{name}' is a bundle; digest mode has none")
            bad = True
        elif signed and partner(name) not in names:
            fail(f"expected-files must also allow '{partner(name)}'")
            bad = True
    if report_duplicates(names, label="expected-files") or bad:
        raise CheckError
    return names


def expected_digests(names: list[str], *, signed: bool = True) -> dict[str, str] | None:
    """Parse expected-digests; None only for the empty default (binding off).

    Digest mode has no other check, so it always requires them.
    """
    raw = os.environ.get("EXPECTED_DIGESTS", "")
    if raw == "":
        if not signed:
            fail(
                "verification: digest needs expected-digests: pass the producer's"
                " expected-digests output and require-expected-digests: true",
            )
            raise CheckError
        if os.environ.get("REQUIRE_EXPECTED_DIGESTS", "false") == "true":
            fail("expected-digests is empty but require-expected-digests is true")
            raise CheckError
        return None
    if "\r" in raw:
        fail("expected-digests contains a carriage return; use LF line endings")
        raise CheckError
    digests: dict[str, str] = {}
    bad = False
    for number, line in enumerate(raw.split("\n"), start=1):
        if line == "":
            continue
        match = DIGEST_LINE_RE.fullmatch(line)
        if not match:
            fail(f"expected-digests line {number} is not '<64 lowercase hex>  <name>'")
            bad = True
            continue
        digest, name = match.groups()
        if problem := name_problem(name):
            fail(f"expected-digests line {number}: name '{shown(name)}' {problem}")
            bad = True
        elif name in digests:
            fail(f"expected-digests lists '{name}' more than once")
            bad = True
        elif name not in names:
            fail(f"expected-digests lists '{name}', which is not in expected-files")
            bad = True
        digests[name] = digest
    if not digests and not bad:
        fail("expected-digests is set but holds no digest line; nothing is verified")
        bad = True
    if bad:
        raise CheckError
    return digests


def artifact_id_problem(artifact_id: str) -> str | None:
    """Return why an artifact-id value is refused, or None."""
    if artifact_id == "none":
        return (
            "is 'none': reusable-sbom.yml ran in report mode, which outputs no"
            " release artifact; use release-assets mode"
        )
    if not ARTIFACT_ID_RE.fullmatch(artifact_id) or int(artifact_id) > MAX_ARTIFACT_ID:
        return f"is not a decimal artifact ID from 1 to {MAX_ARTIFACT_ID}"
    return None


def check_flag(name: str, *, label: str) -> bool:
    """Return a true/false input; print an error and return False otherwise."""
    value = os.environ.get(name, "false")
    if value not in ("true", "false"):
        fail(f"{label} '{shown(value)}' is not true or false")
        raise CheckError
    return value == "true"


def check_inputs(
    *, signed: bool = True
) -> tuple[list[str], dict[str, str] | None, bool]:
    """Validate every input; return expected names, digests and the replace flag.

    signed is False in digest mode: no bundles, and expected-digests required.
    """
    bad = False
    tag = os.environ.get("RELEASE_TAG", "")
    if problem := tag_problem(tag):
        fail(f"release-tag '{shown(tag)}' {problem}")
        bad = True
    artifact_id = os.environ.get("ARTIFACT_ID", "")
    if artifact_id and (problem := artifact_id_problem(artifact_id)):
        fail(f"artifact-id '{shown(artifact_id)}' {problem}")
        bad = True
    source_run = os.environ.get("SOURCE_RUN_ID", "")
    if source_run and (
        not ARTIFACT_ID_RE.fullmatch(source_run)
        or int(source_run) > MAX_ARTIFACT_ID
        or not artifact_id
    ):
        fail("source-run-id requires a safe decimal run ID and relay artifact-id")
        bad = True
    producer = os.environ.get("PRODUCER_SHA", "")
    if producer and not re.fullmatch(r"[a-f0-9]{40}", producer):
        fail("producer-sha must be a full lowercase commit SHA")
        bad = True
    if not artifact_id and not os.environ.get("ARTIFACT_NAME", ""):
        fail("artifact-name is empty: set artifact-name or artifact-id")
        bad = True
    names: list[str] = []
    digests: dict[str, str] | None = None
    replace = False
    try:
        replace = check_flag("REPLACE_EXISTING_ASSETS", label="replace-existing-assets")
        check_flag("REQUIRE_EXPECTED_DIGESTS", label="require-expected-digests")
        names = expected_names(signed=signed)
        digests = expected_digests(names, signed=signed)
    except CheckError:
        bad = True
    if bad:
        raise CheckError
    return names, digests, replace


def binding_notices(digests: dict[str, str] | None) -> None:
    """Say which bindings to earlier-verified bytes this upload does not use."""
    if digests is None:
        notice(
            "expected-digests is not set: the uploaded bytes are not bound to an"
            " earlier check (set expected-digests and require-expected-digests)",
        )
    if not os.environ.get("ARTIFACT_ID", ""):
        notice(
            "artifact-id is not set: the newest artifact named"
            f" '{shown(os.environ.get('ARTIFACT_NAME', ''))}' in this run was used",
        )

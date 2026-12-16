#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Audit plain Trivy CVE suppressions and prepare a verified stale-only edit.

Run with python3 -I from the caller checkout. Only CVE identifiers cross
the job boundary. Never send raw scanner, Docker or policy text to the log.
"""

from __future__ import annotations

import importlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, NamedTuple

CI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CI / "lib"))
comment_sanitize = importlib.import_module("comment_sanitize")

CVE = re.compile(r"CVE-[0-9]{4}-[0-9]{4,}")
ENTRY = re.compile(r"([A-Za-z0-9_.-]+)(?:[ \t]+exp:[0-9]{4}-[0-9]{2}-[0-9]{2})?")
IMAGE = re.compile(r"[a-z0-9][a-zA-Z0-9._:/-]*(?:@sha256:[a-f0-9]{64})?")


class AuditError(ValueError):
    """A fixed diagnostic safe to print in an Actions log."""


class Finding(NamedTuple):
    """One match for a policy ID in an image."""

    image: str
    package: str
    fixed: str


def safe_path(raw: str) -> Path:
    """Reject ambiguous paths and symlinks, including dangling parents."""
    path = Path(raw)
    if not re.fullmatch(r"[a-zA-Z0-9_./-]+", raw) or raw.startswith(("-", "/")):
        raise AuditError("Expected a repository-relative path")
    for part in raw.split("/"):
        if part.lower() in {"", ".", "..", ".git"}:
            raise AuditError("Unsafe path component")
    if any(item.is_symlink() for item in (path, *path.parents)):
        raise AuditError("Refusing a symbolic link")
    return path


def git(*args: str) -> bytes:
    """Read Git metadata without printing repository-controlled diagnostics."""
    return subprocess.check_output(["git", *args], stderr=subprocess.PIPE)


def policy(path: Path) -> str:
    """Accept only a regular policy matching the exact triggering Git blob."""
    if git("rev-parse", "HEAD").decode().strip() != os.environ["GITHUB_SHA"]:
        raise AuditError("Wrong checkout")
    entry = git("ls-tree", "HEAD", "--", str(path))
    if any(p.exists() and not p.is_dir() for p in path.parents):
        raise AuditError("Invalid policy parent")
    if not entry and not path.exists():
        return ""
    if not entry.startswith((b"100644 blob ", b"100755 blob ")) or not path.is_file():
        raise AuditError("Expected a regular tracked policy")
    raw = path.read_bytes()
    if raw != git("show", f"HEAD:{path}"):
        raise AuditError("Policy differs from the triggering revision")
    if (
        b"::" in raw
        or b"##[" in raw
        or b"\0" in raw
        or b"\r" in raw.replace(b"\r\n", b"")
    ):
        raise AuditError("Unsafe policy text")
    return raw.decode("utf-8")


def entries(text: str) -> dict[int, str]:
    """Index CVE lines, preserving duplicate positions and other advisory IDs."""
    found = {}
    for number, line in enumerate(text.split("\n")):
        content = line.partition("#")[0].strip(" \t\r")
        if not content:
            continue
        match = ENTRY.fullmatch(content)
        if not match:
            raise AuditError("Unsupported policy entry")
        identifier = match[1]
        if CVE.fullmatch(identifier):
            found[number] = identifier
        elif identifier.upper().startswith("CVE"):
            raise AuditError("Malformed CVE identifier")
    return found


def rewrite(text: str, stale: set[str]) -> str:
    """Remove only stale entries, keeping even their inline comments."""
    indexed = entries(text)
    if not stale or not stale.issubset(indexed.values()):
        raise AuditError("Cleanup IDs do not match the policy")
    kept = []
    # Split on LF alone, exactly as entries does. Unicode separators in
    # comments must not change which line an index refers to.
    for number, line in enumerate(io.StringIO(text)):
        if indexed.get(number) in stale:
            if "#" not in line:
                continue
            line = line[: len(line) - len(line.lstrip(" \t"))] + line[line.index("#") :]
        kept.append(line)
    edited = "".join(kept)
    if not text.endswith("\n"):
        edited = edited.removesuffix("\n").removesuffix("\r")
    if list(entries(edited).values()) != [
        i for i in indexed.values() if i not in stale
    ]:
        raise AuditError("Unexpected policy change")
    return edited


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Refuse duplicate JSON fields that could conceal findings."""
    result = dict(pairs)
    if len(result) != len(pairs):
        raise AuditError("Duplicate key in Trivy report")
    return result


def nonfinite(_value: str) -> None:
    """Reject the non-JSON number extensions accepted by json.loads."""
    raise AuditError("Non-finite number in Trivy report")


def field(data: dict[str, Any], key: str) -> str:
    """Require a nonempty string without padding or control characters."""
    value = data[key]
    if (
        not isinstance(value, str)
        or not value
        or not value.isprintable()
        or value != value.strip()
    ):
        raise AuditError("Invalid Trivy field")
    return value


def objects(value: object) -> list[dict[str, Any]]:
    """Require an array of objects."""
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise AuditError("Invalid Trivy array")
    return value


def findings(raw: bytes, image: str) -> list[tuple[str, Finding]]:
    """Validate an unsuppressed image report including clean package inventory."""
    report = json.loads(
        raw.decode(), object_pairs_hook=unique, parse_constant=nonfinite
    )
    if (
        not isinstance(report, dict)
        or report["SchemaVersion"] != 2
        or report["ArtifactType"] != "container_image"
        or report["ArtifactName"] != image
        or report.get("Errors")
    ):
        raise AuditError("Incomplete or mismatched Trivy image report")
    if not objects(report["Results"]):
        raise AuditError("No scanned package inventory")
    metadata = report.get("Metadata", {})
    if not isinstance(metadata, dict):
        raise AuditError("Malformed image metadata")
    if metadata.get("OS") and not any(
        item.get("Class") == "os-pkgs" for item in report["Results"]
    ):
        raise AuditError("Detected OS has no package result")
    matches = []
    for result in report["Results"]:
        field(data=result, key="Target")
        field(data=result, key="Type")
        if (
            result["Class"] not in ("os-pkgs", "lang-pkgs")
            or not objects(result["Packages"])
            or result.get("ExperimentalModifiedFindings")
            or result.get("Errors")
        ):
            raise AuditError("Incomplete Trivy result")
        for package in result["Packages"]:
            field(data=package, key="Name")
        for item in objects(result.get("Vulnerabilities", [])):
            identifier = field(data=item, key="VulnerabilityID")
            if identifier.upper().startswith("CVE-") and not CVE.fullmatch(identifier):
                raise AuditError("Malformed CVE in Trivy report")
            name = field(data=item, key="PkgName")
            fixed = item.get("FixedVersion", "")
            if fixed != "":
                field(data=item, key="FixedVersion")
            matches.append(
                (identifier, Finding(image=image, package=name, fixed=fixed))
            )
    return matches


def scan(image: str, source: str, cache: str) -> list[tuple[str, Finding]]:
    """Use a fresh cache, explicit image source and no ambient Trivy policy."""
    command = [
        "trivy",
        "image",
        "--image-src",
        source,
        "--config=",
        "--ignorefile=",
        "--ignore-unfixed=false",
        "--scanners",
        "vuln",
        "--list-all-pkgs",
        "--format",
        "json",
        "--exit-code",
        "0",
        "--skip-version-check",
        "--disable-telemetry",
        "--no-progress",
        "--cache-dir",
        cache,
        image,
    ]
    completed = subprocess.run(
        command,
        check=True,
        capture_output=True,
        cwd=cache,
        env={k: v for k, v in os.environ.items() if not k.startswith("TRIVY_")},
    )
    for line in completed.stderr.decode().splitlines():
        # Trivy can exit successfully after an analyzer failure. Allow only
        # informational logs and the known, harmless severity attribution.
        if not re.match(r"^\S+\tINFO\t", line) and not re.match(
            r"^\S+\tWARN\tUsing severities from other vendors "
            r"for some vulnerabilities\.",
            line,
        ):
            raise AuditError("Unexpected Trivy diagnostic, refusing partial evidence")
    return findings(raw=completed.stdout, image=image)


def collect() -> list[tuple[str, Finding]]:
    """Scan every named registry image and optionally a fresh local build."""
    images = os.environ.get("IMAGES", "").split()
    context = os.environ.get("BUILD_CONTEXT", "")
    if not (images or context) or not all(IMAGE.fullmatch(i) for i in images):
        raise AuditError("Supply image references or a build context")
    matches = []
    with tempfile.TemporaryDirectory() as cache:
        for image in images:
            matches.extend(scan(image=image, source="remote", cache=cache))
        if context:
            root = Path(".") if context == "." else safe_path(context)
            dockerfile = root / "Dockerfile"
            if dockerfile.is_symlink() or not dockerfile.is_file():
                raise AuditError("Expected a regular Dockerfile")
            tag = f"trivyignore-check:{uuid.uuid4().hex}"
            subprocess.run(
                ["docker", "build", "--pull", "--tag", tag, str(root.resolve())],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            try:
                matches.extend(scan(image=tag, source="docker", cache=cache))
            finally:
                subprocess.run(
                    ["docker", "image", "rm", tag],
                    check=True,
                    capture_output=True,
                )
    return matches


def output(key: str, value: str) -> None:
    """Expose only fixed flags and validated CVE IDs to subsequent steps."""
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        print(f"{key}={value}", file=stream)


def audit(ids: set[str]) -> None:
    """Report one verdict per CVE, with any known fix taking precedence."""
    evidence: dict[str, list[Finding]] = {identifier: [] for identifier in sorted(ids)}
    for identifier, match in collect():
        if identifier in evidence:
            evidence[identifier].append(match)
    rows = [
        "## Trivy suppression audit",
        "",
        "| CVE | Status | Image / package / fix |",
        "| --- | --- | --- |",
    ]
    stale = []
    invalid = False
    for identifier, matches in evidence.items():
        if not matches:
            status = "stale"
            stale.append(identifier)
        elif any(item.fixed for item in matches):
            status = "invalid"
            invalid = True
        else:
            status = "valid"
        detail = "<br>".join(
            comment_sanitize.cell_code(
                f"{m.image} / {m.package} / {m.fixed or 'unfixed'}"
            )
            for m in sorted(set(matches))
        )
        rows.append(f"| {identifier} | {status} | {detail} |")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as stream:
        print("\n".join(rows), file=stream)
    output(key="invalid", value=str(invalid).lower())
    output(key="stale", value=" ".join(stale))


def main() -> None:
    """Preflight before installation, audit, or edit the trusted fresh checkout."""
    path = safe_path(os.environ["CONFIG_PATH"])
    text = policy(path)
    ids = set(entries(text).values())
    mode = sys.argv[1]
    if mode == "prune":
        edited = rewrite(text=text, stale=set(os.environ["STALE_IDS"].split()))
        path.write_bytes(edited.encode())
    elif not ids:
        print("No Trivy CVE suppressions to audit.")
    elif mode == "prepare":
        pins = (CI / "versions.env").read_text(encoding="utf-8")
        version = re.search(r'^DEFAULT_TRIVY_VERSION="([^"]+)"$', pins, re.MULTILINE)
        requested = os.environ.get("EXPECTED_VERSION", "")
        if not version or requested not in ("", version[1], f"v{version[1]}"):
            raise AuditError("Requested Trivy version has no pinned digest")
        output(key="needed", value="true")
    elif mode == "scan":
        audit(ids)
    else:
        raise AuditError("Unknown operation")


if __name__ == "__main__":
    try:
        main()
    except AuditError as exc:
        sys.exit(f"Trivy audit failed. {exc}. No cleanup authorized.")
    except subprocess.CalledProcessError as exc:
        sys.exit(f"{exc.cmd[0]} exited with {exc.returncode}. No cleanup authorized.")
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
    ) as exc:
        # Never echo exception text from untrusted JSON or a failed command.
        sys.exit(f"Trivy audit failed ({type(exc).__name__}). No cleanup authorized.")

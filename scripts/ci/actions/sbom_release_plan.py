#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check an SBOM artifact and its release before the release upload (#1750).

Modes: `defaults` prints the default expected names; `check-inputs` validates the
inputs before the download; `plan DIR` checks files, digests and the release's
assets, copies the accepted bytes to DIR/files and writes DIR/upload.list and
DIR/replace.list. Any failure exits 1 before the upload script writes.
Standard library only: run as `python3 -I` from the tooling checkout.
"""

import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:  # python3 -I leaves this directory off sys.path
    sys.path.insert(0, HERE)

# pylint: disable=wrong-import-position
from sbom_release_archive import unpack  # noqa: E402
from sbom_release_attest import verify_attestation  # noqa: E402
from sbom_release_inputs import (  # noqa: E402
    DEFAULT_EXPECTED,
    CheckError,
    asset_key,
    binding_notices,
    check_inputs,
    fail,
    name_problem,
    network_detail,
    notice,
    partner,
    report_duplicates,
    shown,
)
from sbom_release_mode import (  # noqa: E402
    KEYLESS,
    launcher,
    resolve_env,
    write_output,
)
from sbom_release_verify import tag_commit, verify  # noqa: E402

API_DIGEST_RE = re.compile(r"sha256:([0-9a-f]{64})")
# Asset states the REST API reports; anything but "uploaded" is an upload that
# did not finish (gh's --clobber deletes the old asset before it uploads).
ASSET_STATES = ("uploaded", "open", "starter")
Asset = dict[str, Any]


def entry_problem(parts: tuple[str, ...], mode: int, allowed: set[str]) -> str | None:
    """Return why one artifact entry is rejected, or None when it is accepted."""
    rel = shown("/".join(parts))
    problem = name_problem(parts[-1])
    checks = (
        (stat.S_ISLNK(mode), "is a symlink; only regular files are accepted"),
        (stat.S_ISDIR(mode), "is a directory; nested paths are not accepted"),
        (not stat.S_ISREG(mode), "is not a regular file"),
        (len(parts) > 1, "is in a subdirectory; nested paths are rejected"),
        (problem is not None, f"has a name that {problem}"),
        (
            parts[-1] not in allowed,
            "is not an expected SBOM file name",
        ),
    )
    why = next((why for hit, why in checks if hit), None)
    return None if why is None else f"artifact entry '{rel}' {why}"


def artifact_label() -> str:
    """Name the artifact for messages: its ID when one was passed, else its name."""
    artifact_id = os.environ.get("ARTIFACT_ID", "")
    return f"ID {artifact_id}" if artifact_id else os.environ.get("ARTIFACT_NAME", "")


def scan(root: Path, names: list[str], *, signed: bool = True) -> list[str]:
    """Return the accepted top-level file names; raise CheckError on any rejection."""
    entries: list[tuple[tuple[str, ...], int]] = []

    def walk(directory: Path, rel: tuple[str, ...]) -> None:
        """Collect every entry under directory without following symlinks."""
        with os.scandir(directory) as found:
            for entry in sorted(found, key=lambda e: e.name):
                mode = os.lstat(entry.path).st_mode
                entries.append((rel + (entry.name,), mode))
                if stat.S_ISDIR(mode):
                    walk(directory=Path(entry.path), rel=rel + (entry.name,))

    walk(directory=root, rel=())
    if not entries:
        label = shown(artifact_label())
        fail(f"No SBOM files found in downloaded artifact '{label}'")
        raise CheckError
    bad, accepted = False, []
    for parts, mode in entries:
        if not signed and parts[-1].endswith(".bundle"):
            fail(
                f"artifact entry '{shown(parts[-1])}' is a signature bundle:"
                " verification: digest refuses a signed artifact; pass the"
                " producer's verification-mode output instead",
            )
            bad = True
        elif problem := entry_problem(parts, mode=mode, allowed=set(names)):
            fail(problem)
            bad = True
        else:
            accepted.append(parts[0])
    files = [parts[-1] for parts, mode in entries if not stat.S_ISDIR(mode)]
    bad = report_duplicates(files, label="the artifact") or bad
    for name in accepted if signed else ():
        if name.endswith(".bundle") and name.removesuffix(".bundle") not in accepted:
            fail(f"artifact file '{name}' is a bundle without its SBOM file")
            bad = True
        elif not name.endswith(".bundle") and partner(name) not in accepted:
            fail(f"artifact file '{name}' is missing its cosign bundle")
            bad = True
    if bad:
        raise CheckError
    return accepted


def stage(root: Path, *, names: list[str], staging: Path) -> dict[str, str]:
    """Copy each accepted file into staging once, hashing the bytes copied."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    digests = {}
    for name in names:
        try:
            fd = os.open(root / name, flags)
        except OSError as error:
            fail(f"artifact file '{name}' changed during the check: {error.strerror}")
            raise CheckError from None
        with os.fdopen(fd, "rb") as source, (staging / name).open("xb") as target:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                fail(f"artifact file '{name}' is not a regular file")
                raise CheckError
            sha = hashlib.sha256()
            while chunk := source.read(1 << 20):
                sha.update(chunk)
                target.write(chunk)
        digests[name] = sha.hexdigest()
    return digests


def compare_digests(actual: dict[str, str], expected: dict[str, str]) -> None:
    """Fail unless the artifact holds exactly the listed files and digests."""
    bad = False
    for name in sorted(actual):
        if name not in expected:
            fail(f"artifact file '{name}' is not listed in expected-digests")
            bad = True
        elif actual[name] != expected[name]:
            fail(
                f"SHA-256 of '{name}' is {actual[name]}, expected-digests says"
                f" {expected[name]}: the artifact differs from the verified bytes",
            )
            bad = True
    for name in sorted(set(expected) - set(actual)):
        fail(f"'{name}' is listed in expected-digests but missing from the artifact")
        bad = True
    if bad:
        raise CheckError


def gh_failed(args: list[str], *, code: int, stderr: bytes) -> None:
    """Report a failed gh read and raise CheckError."""
    # The end of stderr: the error is the last thing a failing command prints.
    detail = shown(network_detail(stderr.decode("utf-8", "replace")))
    fail(f"gh {args[0]} {args[1]} failed (exit {code}): {detail}")
    raise CheckError


def gh(args: list[str]) -> bytes:
    """Run a read-only gh command; any failure is an error, never 'absent'."""
    command = [launcher(), *args]
    result = subprocess.run(command, capture_output=True, check=False, timeout=300)
    if result.returncode != 0:
        gh_failed(args, code=result.returncode, stderr=result.stderr)
    return result.stdout


def gh_sha256(args: list[str]) -> str:
    """Hash a gh read's output as it streams, without holding it in memory."""
    sha = hashlib.sha256()
    # stderr goes to a file: a full stderr pipe would block gh while stdout is read.
    with tempfile.TemporaryFile() as errors:
        command = [launcher(), *args]
        pipe = subprocess.PIPE
        with subprocess.Popen(command, stdout=pipe, stderr=errors) as process:
            out = process.stdout
            while out is not None and (chunk := out.read(1 << 20)):
                sha.update(chunk)
            code = process.wait(timeout=300)
        errors.seek(0)
        stderr = errors.read()
    if code != 0:
        gh_failed(args, code=code, stderr=stderr)
    return sha.hexdigest()


def is_asset(item: object) -> bool:
    """Return whether one asset-list item has every field this script reads."""
    if not isinstance(item, dict):
        return False
    asset_id, digest = item.get("id"), item.get("digest")
    digest_ok = digest is None or (
        isinstance(digest, str) and API_DIGEST_RE.fullmatch(digest) is not None
    )
    return (
        isinstance(item.get("name"), str)
        and isinstance(asset_id, int)
        and not isinstance(asset_id, bool)
        and asset_id > 0
        and item.get("state") in ASSET_STATES
        and digest_ok
    )


def release_assets(tag: str) -> list[Asset]:
    """Return the release's assets; fail closed when the release cannot be read."""
    repo = os.environ.get("GH_REPO", "")
    try:
        answer = gh(["release", "view", "--json", "apiUrl,tagName", "--", tag])
    except CheckError:
        fail(
            f"cannot read release '{shown(tag)}' in {shown(repo)}: it does not exist"
            " yet, or the API failed or denied the read; it must exist and be readable",
        )
        raise
    try:
        view = json.loads(answer)
    except ValueError:
        view = None
    api = rf"https://[A-Za-z0-9.:-]+/(?:api/v3/)?repos/{re.escape(repo)}/releases/"
    url = str(view.get("apiUrl")) if isinstance(view, dict) else ""
    match = re.fullmatch(api + "([0-9]+)", url, flags=re.IGNORECASE)
    if not match or not isinstance(view, dict) or view.get("tagName") != tag:
        fail(f"release '{shown(tag)}': gh release view returned an unreadable answer")
        raise CheckError
    endpoint = f"repos/{{owner}}/{{repo}}/releases/{match[1]}/assets?per_page=100"
    raw = gh(["api", "--paginate", endpoint]).decode("utf-8", "replace")
    text = raw.strip() or "!"  # an empty answer is unreadable, never "no assets"
    assets: list[Asset] = []
    decoder = json.JSONDecoder()
    while text:
        try:
            page, end = decoder.raw_decode(text)
        except ValueError:
            page, end = None, len(text)
        if not isinstance(page, list) or not all(is_asset(a) for a in page):
            fail(f"release '{shown(tag)}': the asset list is unreadable")
            raise CheckError
        assets.extend(page)
        text = text[end:].lstrip()
    return assets


def asset_sha256(asset: Asset) -> str:
    """Return an existing asset's SHA-256: API digest, else download and hash."""
    match = API_DIGEST_RE.fullmatch(asset.get("digest") or "")
    if match:
        return match[1]
    endpoint = f"repos/{{owner}}/{{repo}}/releases/assets/{asset['id']}"
    return gh_sha256(["api", "-H", "Accept: application/octet-stream", endpoint])


def existing_by_key(tag: str) -> dict[str, Asset]:
    """Map each existing asset by collision key; fail when two share one."""
    existing: dict[str, Asset] = {}
    for asset in release_assets(tag):
        key = asset_key(asset["name"])
        if key in existing:
            pair = f"'{shown(existing[key]['name'])}' and '{shown(asset['name'])}'"
            fail(f"release '{shown(tag)}' lists {pair}, which name the same asset")
            raise CheckError
        existing[key] = asset
    return existing


def plan_existing(
    tag: str, *, digests: dict[str, str], replace: bool
) -> tuple[list[str], list[str]]:
    """Split the staged files into new uploads and opted-in replacements."""
    existing = existing_by_key(tag)
    upload: list[str] = []
    replacing: list[str] = []
    bad = False
    to_replace = "set replace-existing-assets: true to replace it"
    for name in sorted(digests):
        asset = existing.get(asset_key(name))
        if asset is None:
            upload.append(name)
        elif asset["name"] != name:
            other, release = shown(asset["name"]), shown(tag)
            fail(f"release '{release}' has an asset '{other}' stored as '{name}'")
            bad = True
        elif asset["state"] != "uploaded":
            if replace:
                replacing.append(name)
                continue
            fail(
                f"release '{shown(tag)}' has an incomplete asset '{name}' (state"
                f" {asset['state']}): a failed or still running upload; once no other"
                f" run is uploading, delete it or {to_replace}",
            )
            bad = True
        elif asset_sha256(asset) == digests[name]:
            print(f"{name}: identical asset already on release {tag}; not uploaded")
        elif replace:
            replacing.append(name)
        else:
            fail(
                f"release '{shown(tag)}' already has an asset '{name}' with different"
                f" bytes; {to_replace}",
            )
            bad = True
    if bad:
        raise CheckError
    return upload, replacing


def plan(plan_dir: Path) -> None:
    """Run every check, stage the accepted bytes and write the upload lists."""
    mode = resolve_env()
    signed = mode != "digest"
    names, expected, replace = check_inputs(signed=signed)
    root = Path(os.environ["SBOM_ARTIFACT_DIR"])
    if root.is_symlink():
        fail("SBOM artifact directory is a symlink")
        raise CheckError
    if os.environ.get("SBOM_ARCHIVE") == "true":
        root = unpack(root, names=names, destination=plan_dir / "download")
    accepted = scan(root, names=names, signed=signed)
    staging = plan_dir / "files"
    staging.mkdir(mode=0o700)
    digests = stage(root, names=accepted, staging=staging)
    if expected is not None:
        compare_digests(digests, expected=expected)
    tag = os.environ["RELEASE_TAG"]
    upload, replacing = plan_existing(tag, digests=digests, replace=replace)
    commit = tag_commit(tag, gh=gh)
    if mode in KEYLESS:
        verify(staging, digests=digests, commit=commit)
    elif signed:
        verify_attestation(staging, digests=digests, commit=commit)
    else:
        notice(
            "verification: digest is integrity only: the files match the producer's"
            " same-run SHA-256 digests; no signer identity is checked",
        )
    binding_notices(expected)
    (plan_dir / "upload.list").write_text("".join(f"{n}\n" for n in upload))
    (plan_dir / "replace.list").write_text("".join(f"{n}\n" for n in replacing))


def main(argv: list[str]) -> int:
    """Dispatch on the mode argument."""
    try:
        if argv[1:] == ["defaults"]:
            print("\n".join(DEFAULT_EXPECTED))
        elif argv[1:] == ["check-inputs"]:
            mode = resolve_env()
            check_inputs(signed=mode != "digest")
            write_output("verification-mode", mode)
        elif len(argv) == 3 and argv[1] == "plan":
            plan(Path(argv[2]))
        else:
            fail("usage: sbom_release_plan.py defaults | check-inputs | plan DIR")
            return 2
    except CheckError:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

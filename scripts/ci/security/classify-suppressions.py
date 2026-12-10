#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Classify vulnerability suppressions as active, stale, or expired.

Standalone version — does not depend on the lintro Python package.
Reads osv-scanner probe output from stdin and the suppression TOML from
CONFIG_PATH (default: .osv-scanner.toml). Outputs a JSON object with stale,
expired, active and not_understood arrays plus an ``expired_until`` map of
expired ID to its ISO date or datetime.

Stale and expired are distinct outcomes: stale means the vulnerability is no
longer present (safe to auto-remove), while expired means the suppression
timebox lapsed and a human must re-evaluate it (flag, do not remove). An
entry the classifier does not fully understand is never stale: it is left
alone and listed in ``not_understood``.

Usage:
    osv-scanner scan --recursive --format json --config <probe-config> . \
        | python3 classify-suppressions.py
    python3 classify-suppressions.py --stale-json first-pass.json < classification.json
    python3 classify-suppressions.py --rows < classification.json
    python3 classify-suppressions.py --check-paths <scan-root>
    python3 classify-suppressions.py --expired

    check-vuln-suppressions.sh probes with a config that sets
    ``ScanGoModVersion = true`` so osv-scanner 2.4.0 and later still report Go
    toolchain advisories from go.mod, and retries with /dev/null on older
    releases that reject the key.

    ``--stale-json`` prints the ``stale`` array of a classification exactly,
    for the remover. ``--rows`` prints one ``CATEGORY<TAB>text<TAB>date`` row
    per entry for logs and summaries, every value in a printable form (see
    ``shown``); nothing derived from the rows decides what is removed.
    ``--check-paths`` fails when any path under the scan root (the root
    included) has a control character or is not valid UTF-8, because
    osv-scanner prints paths raw and such a name could split one of its
    messages into lines that the repository controls. ``--expired`` reads the
    suppression file alone and reports expired and not-understood entries,
    so they are flagged even when the scan is refused. The default mode needs
    ``PROBE_EXIT`` and ``PROBE_STDERR_FILE`` and marks its result
    ``scan_checked``; ``--stale-json`` refuses a classification without it,
    and takes the ``--expired`` pass as an argument: an ID expired or held
    back in either pass is never removed, and if one is stale in the second
    pass the step fails. ``--expired`` and the default mode decide expiry at
    ``CHECK_NOW`` (``YYYY-MM-DDTHH:MM:SSZ``), which they require.

Suppression file (matches osv-scanner 2.7.1, ``internal/config``):
    An ``[[IgnoredVulns]]`` entry is understood only when every key is one of
    ``id`` and ``reason`` (strings) or ``ignoreUntil`` and ``effectiveUntil``
    (a TOML date or date-time), spelled exactly so, and the ``id`` is a
    non-empty string without surrounding whitespace or characters that are
    not printable. osv-scanner matches key names regardless of case and
    refuses unknown keys, so any other key, a key spelled with other case, a
    value of another type, or a bare time makes the entry "not understood":
    it is reported, never stale, and neither is any ID it might carry (every
    string under a key that is ``id`` regardless of case, and that ID without
    surrounding whitespace or characters that are not printable). A top-level
    key that is ``IgnoredVulns`` in other case holds back every ID.

    The timebox is ``effectiveUntil`` when set, otherwise ``ignoreUntil``. As
    in osv-scanner, an entry stops being in effect at that instant: a date
    means midnight at its start and a date-time without an offset means that
    time, both in the machine's current UTC offset; a date-time with an
    offset is exact. Expired means the instant has passed or is now.

    An ID listed more than once is reported once, in the category of its
    strictest copy (expired before active or stale), with a warning.

Probe output (matches osv-scanner 2.7.1, ``pkg/models/results.go``):
    Only what ``osv-scanner scan --recursive --format json --config <file>``
    can print is accepted; anything else fails the run instead of passing
    for a clean scan. The top level is an object with a ``results`` array (a
    clean scan prints ``"results": []``). Each result has a non-empty
    ``packages`` array. Without licence scanning or deprecation flags a
    package is listed only for its vulnerabilities, so each has a
    ``package`` object, non-empty ``vulnerabilities`` and ``groups`` arrays,
    and its groups list exactly its vulnerability IDs. Every ID and alias is
    a non-empty string. Duplicate keys and ``NaN``/``Infinity`` are refused.
    Every ID and alias counts as present, as osv-scanner matches a
    suppression against every alias in a group.

Probe run (set by check-vuln-suppressions.sh; both required in the default
mode, which fails without them):
    PROBE_EXIT         osv-scanner's exit status (0 or 1). It must be the
                       status the output implies: 1 when a vulnerability is
                       called and not unimportant, 0 otherwise.
    PROBE_STDERR_FILE  File holding osv-scanner's stderr. osv-scanner prints
                       every message there without a level, and keeps exit
                       status 1 when an extractor or enricher failed. The
                       scan is trusted only when every non-empty line, on
                       its own, has a form a complete scan prints and that
                       cannot mean a package with an identity to look up,
                       or a file, went unchecked (``_HEALTHY_LINES``); any
                       other line fails the run,
                       quoted in the error so it can be reported and the
                       list extended. The caller runs the probe without
                       call analysis (``--no-call-analysis=all``) and checks
                       paths first (``--check-paths``), so no message spans
                       lines.

Environment:
    CONFIG_PATH  Path to suppression TOML (default: .osv-scanner.toml)

Exit codes:
    0 - Success (JSON or rows printed to stdout)
    1 - Error, with one ERROR line: empty, malformed or incomplete probe
        output, a suppression file that cannot be read or does not hold an
        array of tables, an unusable classification, or an unknown argument
"""

# pylint: disable=invalid-name  # CLI script; hyphenated filename is the invocation contract

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple, NoReturn

try:
    import suppression_rules as rules
except ImportError:  # python3 -I leaves scripts/ci/lib off sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
    import suppression_rules as rules

# The suppression file's rules live in scripts/ci/lib/suppression_rules.py,
# shared with format-security-comment.py; these names stay importable here.
Classification = rules.Classification
SuppressionEntry = rules.SuppressionEntry
Suppressions = rules.Suppressions
same_name = rules.same_name
shown = rules.shown
_kind = rules.kind

_SAFE_TEXT = re.compile(r"[ !\"$&'()*+,./0-9:;<=>?@A-Z\[\\\]^_a-z{}~-]*")
_DISPLAY_LIMIT = 200
# Every stderr line a complete `osv-scanner scan --recursive --format json
# --no-call-analysis=all --config <file> .` prints at v2.7.1 (osv-scalibr
# c80efcc25cd9) that cannot mean a package with an identity to look up, or a
# file, went unchecked, and only those. Each prefix starts exactly one
# message in either codebase, and every variable part is a number, a
# duration, a %q-quoted path or a parsed URL, or
# a path that --check-paths has made sure holds no control character:
#   osv-scanner pkg/osvscanner/scan.go:248: the walk starts (always ".")
#   osv-scanner pkg/osvscanner/stats.go:44: a file was read without error
#     (an extractor error skips this line); output.Form gives "1 package"
#   osv-scalibr extractor/filesystem/filesystem.go:318, :343, :762: the walk
#     starts, ends, and reports progress
#   osv-scalibr enricher/transitivedependency/pomxml/pomxml.go:168: a notice
#     printed before Maven resolution, whose failures are separate lines
#   osv-scalibr clients/datasource/maven_registry.go:267: a pom.xml names its
#     own repository; printed only after the URL parsed
#   osv-scanner internal/scalibrannotator/filter/filter.go:174: packages with
#     no ecosystem, name and version (or commit) to look up, such as an
#     unpinned requirement, a Maven version from a parent or BOM, a Go
#     replace to a local directory or an npm file: dependency; no suppression
#     can be in effect for them in any scan
# Not listed, so they fail the run: the short-commit-hash line of the same
# file (a package with a known identity that was not queried), and every
# other error or warning.
_UNIT = r"(?:ns|µs|us|ms|s|m|h)"
_DURATION = rf"(?:[0-9][0-9.]*{_UNIT})+"
_PACKAGES = r"(?:1 package|(?:[02-9]|[1-9]\d+) packages)"
_RATE = r"\d+\.\d inodes/s"
_QUOTED = r'path: ".*"'
_HEALTHY_LINES = (
    re.compile(r"Scanning dir \."),
    re.compile(rf"Scanned \S.* file and found {_PACKAGES}"),
    re.compile(r"Filtered [1-9]\d* local/unscannable package/s from the scan\."),
    re.compile(r"Starting filesystem walk for root: \S.*"),
    re.compile(
        r"End status: \d+ dirs visited, \d+ inodes visited, \d+ Extract calls, "
        rf"{_DURATION} elapsed, {_DURATION} wall time",
    ),
    re.compile(rf"Status: new inodes: \d+, {_RATE}, new extract calls: \d+, {_QUOTED}"),
    re.compile(
        r"Warning: enricher transitivedependency/pomxml may be risky when run on "
        r"untrusted artifacts\. Please ensure you trust the source code and "
        r"artifacts\.",
    ),
    re.compile(r"The default Maven registry is being overwritten from \S+ to \S+"),
)


class Probe(NamedTuple):
    """The IDs a probe reports, and the exit status its output implies."""

    ids: set[str]
    expected_exit: int


def _fail(message: str) -> NoReturn:
    """Print ``message`` as one ERROR line and exit 1."""
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(1)


def read_suppressions(toml_path: Path) -> rules.Suppressions:
    """Read [[IgnoredVulns]] entries, warning about each one left alone.

    See :func:`suppression_rules.read_suppressions`; a file that cannot be
    read, or does not hold an array of tables, fails with one ERROR line.
    """
    try:
        suppressions = rules.read_suppressions(toml_path)
    except rules.SuppressionFileError as exc:
        _fail(str(exc))
    _warn(rules.read_warnings(suppressions))
    return suppressions


def _warn(warnings: list[str]) -> None:
    """Print each warning as one WARNING line on stderr."""
    for warning in warnings:
        print(f"WARNING: {warning}", file=sys.stderr)


def parse_suppressions(toml_path: Path) -> list[rules.SuppressionEntry]:
    """Parse the understood [[IgnoredVulns]] entries from .osv-scanner.toml."""
    entries: list[rules.SuppressionEntry] = read_suppressions(toml_path).entries
    return entries


def _fail_parse(detail: str) -> NoReturn:
    """Fail with one ERROR line about the osv-scanner JSON output."""
    _fail(f"failed to parse osv-scanner JSON output: {detail}")


def _array(
    container: dict[str, Any],
    key: str,
    where: str,
    *,
    optional: bool = False,
    allow_empty: bool = False,
) -> list[Any]:
    """Return ``container[key]`` as osv-scanner writes it, or fail.

    Args:
        container: The JSON object holding the array.
        key: The array's key.
        where: The container's path, for the error message.
        optional: The field has ``omitempty``, so it may be absent.
        allow_empty: The array may be empty (only ``results``).

    Returns:
        The array's items.
    """
    path = f"{where}.{key}"
    if key not in container:
        if not optional:
            _fail_parse(f"{path} is missing")
        return []
    value = container[key]
    if not isinstance(value, list):
        _fail_parse(f"{path} is {_kind(value)}, not an array")
    if not value and not allow_empty:
        _fail_parse(f"{path} is an empty array, which osv-scanner never writes")
    return value


def _objects(container: dict[str, Any], key: str, where: str) -> list[dict[str, Any]]:
    """Return a required, non-empty ``container[key]`` of objects, or fail."""
    items = _array(container, key, where)
    for item in items:
        if not isinstance(item, dict):
            _fail_parse(f"{where}.{key} holds {_kind(item)}, not an object")
    return items


def _id(value: object, path: str) -> str:
    """Return ``value`` if it is a non-empty string, or fail."""
    if not isinstance(value, str) or not value:
        _fail_parse(f"{path} is {_kind(value)}, not a non-empty string")
    return value


def _ids(
    container: dict[str, Any],
    key: str,
    where: str,
    *,
    optional: bool,
) -> list[str]:
    """Return an array of IDs; every item must be a non-empty string."""
    items = _array(container, key, where, optional=optional)
    return [_id(item, f"{where}.{key}[]") for item in items]


def _group_is_important(group: dict[str, Any]) -> bool:
    """Return whether a group makes osv-scanner exit 1 (``GroupInfo``).

    A group counts unless its ``experimental_analysis`` says no ID is called,
    or that one is unimportant.
    """
    analysis = group.get("experimental_analysis", {})
    if not isinstance(analysis, dict) or not all(
        isinstance(item, dict) for item in analysis.values()
    ):
        _fail_parse("groups[].experimental_analysis is not an object of objects")
    names = ("called", "unimportant")
    flags = [item.get(name, False) for item in analysis.values() for name in names]
    if not all(isinstance(flag, bool) for flag in flags):
        _fail_parse("groups[].experimental_analysis holds a flag that is not a boolean")
    called = not analysis or any(item.get("called") for item in analysis.values())
    unimportant = any(item.get("unimportant") for item in analysis.values())
    return called and not unimportant


def _package_ids(pkg: dict[str, Any]) -> tuple[set[str], bool]:
    """Return a package's IDs and aliases, and whether it is important."""
    if not isinstance(pkg.get("package"), dict):
        _fail_parse("packages[].package is missing or not an object")
    for extra in ("licenses", "license_violations"):
        if extra in pkg:
            _fail_parse(f"packages[].{extra} is present, but no licences are scanned")
    if "deprecated" in pkg["package"]:
        _fail_parse("packages[].package.deprecated is present, but it is not requested")
    ids: set[str] = set()
    vuln_ids: set[str] = set()
    for vuln in _objects(pkg, "vulnerabilities", "packages[]"):
        vuln_ids.add(_id(vuln.get("id"), "vulnerabilities[].id"))
        ids.update(_ids(vuln, "aliases", "vulnerabilities[]", optional=True))
    group_ids: set[str] = set()
    important = False
    for group in _objects(pkg, "groups", "packages[]"):
        group_ids.update(_ids(group, "ids", "groups[]", optional=False))
        ids.update(_ids(group, "aliases", "groups[]", optional=False))
        important = _group_is_important(group) or important
    if group_ids != vuln_ids:
        _fail_parse("packages[].groups do not list the package's vulnerability IDs")
    return ids | vuln_ids, important


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build a JSON object, failing on a duplicate key."""
    seen: set[str] = set()
    for key, _ in pairs:
        if key in seen:
            _fail_parse(f"duplicate key '{shown(key)}'")
        seen.add(key)
    return dict(pairs)


def _no_constant(name: str) -> NoReturn:
    """Fail on a JSON constant (``NaN``, ``Infinity``) osv-scanner never writes."""
    _fail_parse(f"{name} is not a JSON value osv-scanner writes")


def parse_probe(probe_output: str) -> Probe:
    """Read osv-scanner JSON output: its IDs and the exit status it implies.

    Output whose shape differs from osv-scanner's (see the module docstring)
    is an error, never an empty scan: missing IDs would make present
    vulnerabilities look resolved and their suppressions would be removed.
    """
    try:
        data = json.loads(
            probe_output,
            object_pairs_hook=_unique_keys,
            parse_constant=_no_constant,
        )
    except ValueError as e:  # JSONDecodeError, or an integer too long to read
        _fail_parse(str(e))
    except RecursionError:
        _fail_parse("nested too deeply to read")
    if not isinstance(data, dict):
        _fail_parse(f"expected an object, got {_kind(data)}")

    ids: set[str] = set()
    important = False
    results = _array(data, "results", "output", allow_empty=True)
    for result in results:
        if not isinstance(result, dict):
            _fail_parse(f"output.results holds {_kind(result)}, not an object")
        for pkg in _objects(result, "packages", "results[]"):
            package_ids, package_important = _package_ids(pkg)
            ids |= package_ids
            important = package_important or important
    return Probe(ids, 1 if important else 0)


def parse_probe_vuln_ids(probe_output: str) -> set[str]:
    """Extract every vulnerability ID and alias from osv-scanner JSON output."""
    return parse_probe(probe_output).ids


def stderr_problem(stderr: str) -> str | None:
    """Return the first stderr line a complete scan does not print, or None.

    Every non-empty physical line must match one of ``_HEALTHY_LINES`` on its
    own; no message is accepted across lines.
    """
    for raw in stderr.split("\n"):
        line = raw.rstrip()
        if line and not any(form.fullmatch(line) for form in _HEALTHY_LINES):
            return line
    return None


def control_path(root: str) -> str | None:
    """Return the first unsafe path at or under ``root``, or None.

    A path is unsafe when it holds a control character, or bytes that are not
    valid UTF-8 (``os.walk`` hands them back as surrogates). The root is
    checked as given, as an absolute path and with symbolic links resolved,
    since osv-scanner prints absolute paths. Every name under the root is
    checked; symbolic links are not followed, but their names are checked.
    Files the scanner reaches in other ways (a requirements ``-r`` include
    that follows a symbolic link or leaves the root) are not checked.
    """
    given = Path(root)
    paths = [root, str(given.absolute()), str(given.resolve())]
    for directory, dirs, files in os.walk(root, onerror=_unlistable):
        paths.extend(str(Path(directory, name)) for name in dirs + files)
    for path in paths:
        if path_problem(path) is not None:
            return path
    return None


def path_problem(path: str) -> str | None:
    """Say why ``path`` is unsafe to see in osv-scanner's output, or None."""
    categories = {unicodedata.category(char) for char in path}
    if "Cs" in categories:
        return "is not valid UTF-8"
    if "Cc" in categories:
        return "holds a control character"
    return None


def _unlistable(error: OSError) -> NoReturn:
    """Fail when a directory under the checked root cannot be listed."""
    _fail(f"cannot list {shown(str(error.filename))} to check paths: {error.strerror}")


def check_probe_run(probe: Probe) -> None:
    """Fail when the probe run says the scan may be incomplete.

    ``PROBE_EXIT`` and ``PROBE_STDERR_FILE`` are both required (see the
    module docstring): without them the scan cannot be checked.
    """
    exit_text = os.environ.get("PROBE_EXIT")
    stderr_path = os.environ.get("PROBE_STDERR_FILE")
    if exit_text is None or stderr_path is None:
        _fail(
            "PROBE_EXIT and PROBE_STDERR_FILE must both be set: without them "
            "the scan cannot be checked, so nothing is classified",
        )
    if exit_text not in ("0", "1"):
        _fail(f"PROBE_EXIT must be 0 or 1, not {shown(exit_text)}")
    if int(exit_text) != probe.expected_exit:
        _fail(
            f"osv-scanner exited {exit_text} but its output implies "
            f"{probe.expected_exit}; the scan is inconsistent, so nothing "
            "is classified",
        )
    try:
        lines = Path(stderr_path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        _fail(f"cannot read PROBE_STDERR_FILE {shown(stderr_path)}: {exc.strerror}")
    line = stderr_problem(lines)
    if line is not None:
        _fail(
            "osv-scanner printed a line that a complete scan does not print, "
            "so the scan may be incomplete and nothing is classified or "
            f"removed: {_display(line)}. If the line is harmless, report it so "
            "the list of known osv-scanner messages can be extended.",
        )


def check_now() -> datetime:
    """Return ``CHECK_NOW``, the one instant every expiry decision uses.

    See :func:`suppression_rules.parse_check_now`; anything else fails with
    one ERROR line.
    """
    try:
        instant: datetime = rules.parse_check_now(os.environ.get("CHECK_NOW", ""))
    except rules.CheckNowError as exc:
        _fail(str(exc))
    return instant


def classify(
    entries: list[rules.SuppressionEntry],
    probe_ids: set[str],
    now: datetime | None = None,
    *,
    unclassified: frozenset[str] | set[str] = frozenset(),
    not_understood: list[str] | None = None,
) -> rules.Classification:
    """Classify suppressions, printing each warning as one WARNING line.

    See :func:`suppression_rules.classify` for the arguments.
    """
    classified = rules.classify(
        entries,
        probe_ids,
        now,
        unclassified=unclassified,
        not_understood=not_understood,
    )
    _warn(classified.warnings)
    return classified.classification


def _string_list(data: dict[str, Any], key: str) -> list[str]:
    """Return ``data[key]`` as a list of strings, or fail."""
    value = data.get(key)
    if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
        _fail(f"classification JSON: {key} must be an array of strings")
    return value


def load_classification(text: str) -> rules.Classification:
    """Read a classification printed by this script, or fail."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        _fail(f"classification JSON is not readable: {type(exc).__name__}")
    if not isinstance(data, dict):
        _fail(f"classification JSON: expected an object, got {_kind(data)}")
    until = data.get("expired_until")
    bad_until = "classification JSON: expired_until must map IDs to strings"
    if not isinstance(until, dict):
        _fail(bad_until)
    if not all(isinstance(value, str) for value in until.values()):
        _fail(bad_until)
    checked = data.get("scan_checked")
    if not isinstance(checked, bool):
        _fail("classification JSON: scan_checked must be true or false")
    return Classification(
        active=_string_list(data, "active"),
        stale=_string_list(data, "stale"),
        expired=_string_list(data, "expired"),
        expired_until=until,
        not_understood=_string_list(data, "not_understood"),
        scan_checked=checked,
        held_back=_string_list(data, "held_back"),
    )


def _display(text: str) -> str:
    """Return ``text`` printable (see ``shown``) and at most a few hundred long."""
    safe = text if _SAFE_TEXT.fullmatch(text) and "::" not in text else shown(text)
    if len(safe) <= _DISPLAY_LIMIT:
        return safe
    return f"{safe[:_DISPLAY_LIMIT]}... ({len(safe) - _DISPLAY_LIMIT} more characters)"


def shell_rows(result: rules.Classification) -> list[str]:
    """Return ``CATEGORY<TAB>text<TAB>date`` rows, every value printable."""
    rows = [f"STALE\t{_display(shown(vuln_id))}\t" for vuln_id in result.stale]
    rows += [f"ACTIVE\t{_display(shown(vuln_id))}\t" for vuln_id in result.active]
    for vuln_id in result.expired:
        until = result.expired_until.get(vuln_id, "")
        rows.append(f"EXPIRED\t{_display(shown(vuln_id))}\t{_display(until)}")
    rows += [f"NOT_UNDERSTOOD\t{_display(text)}\t" for text in result.not_understood]
    return rows


def _config_path() -> Path:
    """Return ``CONFIG_PATH``, the suppression file (default ``.osv-scanner.toml``)."""
    return Path(os.environ.get("CONFIG_PATH", ".osv-scanner.toml"))


def expiry_only(toml_path: Path, now: datetime) -> rules.Classification:
    """Classify the file alone: expired and not-understood entries.

    See :func:`suppression_rules.expiry_only`; the file's warnings and the
    classification's are printed, and an unreadable file fails.
    """
    try:
        classified = rules.expiry_only(toml_path, now)
    except rules.SuppressionFileError as exc:
        _fail(str(exc))
    _warn(classified.warnings)
    return classified.classification


def removable(first: rules.Classification, second: rules.Classification) -> list[str]:
    """Return the second pass's stale IDs, or fail if a pass disagrees.

    An ID expired or held back in either pass is never removed. If such an
    ID is stale in the second pass, the passes contradict each other and
    nothing is removed.
    """
    kept = set(first.expired) | set(first.held_back)
    kept |= set(second.expired) | set(second.held_back)
    clash = sorted(kept & set(second.stale))
    if clash:
        names = ", ".join(shown(vuln_id) for vuln_id in clash)
        _fail(
            "the two passes disagree: expired or held back in one, stale in "
            f"the other ({_display(names)}), so nothing is removed",
        )
    stale: list[str] = second.stale
    return stale


def _first_pass(path: str) -> rules.Classification:
    """Read the first-pass classification from ``path``, or fail."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        _fail(f"cannot read the first pass {shown(path)}: {exc}")
    return load_classification(text)


def main() -> None:
    """Entry point."""
    mode = sys.argv[1:]
    if mode == ["--rows"]:
        for line in shell_rows(load_classification(sys.stdin.read())):
            print(line)
        return
    if len(mode) == 2 and mode[0] == "--stale-json":
        result = load_classification(sys.stdin.read())
        if not result.scan_checked:
            _fail(
                "classification JSON: the scan was not checked (scan_checked "
                "is not true), so no ID may be removed",
            )
        print(json.dumps(removable(_first_pass(mode[1]), result)))
        return
    if mode == ["--expired"]:
        print(json.dumps(asdict(expiry_only(_config_path(), check_now()))))
        return
    if len(mode) == 2 and mode[0] == "--check-paths":
        path = control_path(mode[1])
        if path is not None:
            _fail(
                f"a path under the scan root {path_problem(path)}, so "
                "osv-scanner's messages about it cannot be read safely and "
                f"nothing is classified or removed: {_display(path)}",
            )
        return
    if mode:
        _fail(
            f"unknown arguments {mode!r}; expected none, --rows, "
            "--stale-json <first-pass>, --expired or --check-paths <root>",
        )

    suppressions = read_suppressions(_config_path())

    probe_output = sys.stdin.read()
    if not probe_output.strip():
        _fail(
            "osv-scanner produced no output — cannot classify suppressions "
            + "without scan results",
        )

    probe = parse_probe(probe_output)
    check_probe_run(probe)
    result = classify(
        suppressions.entries,
        probe.ids,
        check_now(),
        unclassified=suppressions.held_back,
        not_understood=suppressions.not_understood,
    )
    print(json.dumps(asdict(replace(result, scan_checked=True))))


if __name__ == "__main__":
    main()

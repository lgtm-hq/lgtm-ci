#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# For license details, see the repository root LICENSE file.
"""Read the line and branch rates of one untrusted Cobertura XML file (#1692).

Runs as ``python3 -I`` from the tooling checkout on any runner ``python3``
(3.10 on ubuntu-22.04): standard library only. ``extract.sh`` calls it for
every Cobertura report, so the comment, the summary, the merge, the threshold
check and the badge read the same two numbers.

Output, one line: ``LINE BRANCH``, each a percentage with two decimals,
``absent`` (the root element has no such attribute) or ``invalid``. The rates
are the ``line-rate`` and ``branch-rate`` attributes of the document root,
which must be a single ``<coverage>`` element; nested elements, comments,
CDATA and other attributes are never read. A present rate must be a decimal
from 0 to 1, written plainly or in scientific notation (coverage.py writes
``%.4g``, so ``1.234e-05`` is a real rate of 0.001234%, which rounds to
0.00); an empty, signed or malformed rate, or one above 1, is invalid. A file
that is not well-formed XML, or not such a document, gives ``invalid
invalid`` and a reason on stderr. The exit status is 0 whenever a line was
printed, 2 on a usage error. With ``--kcov`` the shell gate gets
``LINE BRANCH LINES_VALID LINES_COVERED`` with both rates as written, or
``invalid`` if any required field is missing or the report is inconsistent.
The shell gate accepts a legacy root alone. When there are elements below it,
the lines the classes list must add up to both counts. Shards always require
that reconciliation. A namespace prefix is refused in either kcov reader.

Safety: the text checks of ``junit_cases.py`` (strict UTF-8, no NUL byte, no
other declared encoding) and its expat setup (parameter entities never read,
every entity declaration, notation, external or skipped entity reference
refused), shared through ``check_prolog`` and ``safe_parser``. The
one difference: kcov (v43, v44 the pinned version) writes
``<!DOCTYPE coverage SYSTEM 'http://cobertura.sourceforge.net/xml/coverage-04.dtd'>``
(src/writers/cobertura-writer.cc), and Java Cobertura and gcovr write the
same form. Exactly that inert form is accepted: the name ``coverage``, a
``SYSTEM`` identifier from ``COBERTURA_DTDS``, no public identifier and no
internal subset. It is never resolved or fetched. Any other DOCTYPE is
refused.
"""

from __future__ import annotations

import re
import struct
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

HERE = str(Path(__file__).resolve().parent)
if HERE not in sys.path:  # python3 -I leaves this directory off sys.path
    sys.path.insert(0, HERE)

import junit_cases  # noqa: E402  # pylint: disable=wrong-import-position
from junit_cases import (  # noqa: E402  # pylint: disable=wrong-import-position
    Unreadable,
    safe_name,
)

#: Coverage reports are larger than JUnit files; the whole file is read once.
MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_DEPTH = 64
#: The DTD system identifiers Cobertura producers write; never fetched.
COBERTURA_DTDS = frozenset(
    {
        "http://cobertura.sourceforge.net/xml/coverage-03.dtd",
        "http://cobertura.sourceforge.net/xml/coverage-04.dtd",
        "https://cobertura.sourceforge.net/xml/coverage-03.dtd",
        "https://cobertura.sourceforge.net/xml/coverage-04.dtd",
        "https://raw.githubusercontent.com/cobertura/web/master/htdocs/xml/coverage-04.dtd",
    },
)
_RATE = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,20})?(?:[eE][-+]?[0-9]{1,3})?")
#: XML's S production (#1692): Python's ``\s`` also matches a vertical tab
#: or a no-break space, which XML does not allow between declaration tokens.
_XML_SPACE = r"[ \t\r\n]"
_DOCTYPE = re.compile(
    rf"<!DOCTYPE{_XML_SPACE}+coverage{_XML_SPACE}+SYSTEM{_XML_SPACE}+"
    rf"""(["'])([^"'<>\[\]]*)\1{_XML_SPACE}*>""",
)
_WHOLE = re.compile(r"[0-9]{1,20}")
_ATTRIBUTES = ("line-rate", "branch-rate")
_ROOT_FIELDS = (
    *_ATTRIBUTES,
    "lines-valid",
    "lines-covered",
    "branches-valid",
    "branches-covered",
    "branches-rate",
)
_NOT_COBERTURA_DTD = "the report declares a DOCTYPE that is not the Cobertura DTD"


class _InertDoctype:  # pylint: disable=too-few-public-methods
    """Prolog hook: allow ``<!DOCTYPE coverage SYSTEM '<known DTD>'>``.

    It records where the declaration is, so ``read_rates`` can blank it
    before parsing, and refuses a second one.
    """

    def __init__(self) -> None:
        self.spans: list[tuple[int, int]] = []

    def __call__(self, text: str, pos: int) -> int:
        """Judge the declaration at ``pos``; return the position after it."""
        inert = _DOCTYPE.match(text, pos)
        # One DOCTYPE only: once blanked, expat could no longer see a second.
        if not inert or inert.group(2) not in COBERTURA_DTDS or self.spans:
            raise Unreadable(_NOT_COBERTURA_DTD)
        self.spans.append(inert.span())
        return inert.end()


def _blanked(text: str, spans: list[tuple[int, int]]) -> bytes:
    """Return ``text`` as UTF-8 with each span replaced by spaces.

    Without the DOCTYPE, expat parses a document with no DTD at all, where an
    undeclared entity reference (``&r;``) is a well-formedness error in an
    attribute value as much as in content. With the DOCTYPE's external subset
    in place, expat silently drops such a reference from an attribute value
    (``line-rate="&r;1"`` read as ``1``) without calling any handler (#1692).
    """
    for start, end in spans:
        text = text[:start] + " " * (end - start) + text[end:]
    return text.encode("utf-8")


def _doctype(
    name: str,
    system_id: str | None,
    public_id: str | None,
    subset: int,
) -> None:
    """Expat handler: allow only the inert Cobertura DOCTYPE."""
    inert = name == "coverage" and public_id is None and not subset
    if not inert or system_id not in COBERTURA_DTDS:
        raise Unreadable(_NOT_COBERTURA_DTD)


class _Root:  # pylint: disable=too-few-public-methods
    """Expat start handler that keeps the root element's rates and counts."""

    def __init__(self) -> None:
        self.depth = 0
        self.rates: dict[str, str] | None = None

    def start(self, name: str, attrs: dict[str, str]) -> None:
        """Handle an element start."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise Unreadable(f"elements nested deeper than {MAX_DEPTH}")
        if self.rates is None:
            if name != "coverage":
                raise Unreadable(f"root element <{safe_name(name)}> is not <coverage>")
            self.rates = {key: attrs[key] for key in _ROOT_FIELDS if key in attrs}

    def end(self, _name: str) -> None:
        """Handle an element end."""
        self.depth -= 1


class _LineHits(_Root):  # pylint: disable=too-few-public-methods
    """Also keep the hits of every line (#1720).

    A line that cannot be placed or read is refused: leaving an uncovered line
    out would raise the merged percentage (#1692). No message quotes a file
    name: it is free text, and messages reach logs and job summaries.
    """

    def __init__(self) -> None:
        super().__init__()
        self.hits: dict[str, dict[int, int]] = {}
        self.filename: str | None = None
        self.has_children = False

    def start(self, name: str, attrs: dict[str, str]) -> None:
        """Handle an element start."""
        super().start(name, attrs)
        if self.depth > 1:
            self.has_children = True
        if ":" in name or any(":" in key for key in attrs):
            raise Unreadable("an element or attribute has a prefixed name")
        if name == "class":
            if self.filename is not None:
                raise Unreadable("a <class> inside another <class>")
            if not attrs.get("filename"):
                raise Unreadable("a <class> has no filename")
            self.filename = attrs["filename"]
            self.hits.setdefault(self.filename, {})
        elif name == "line":
            if self.filename is None:
                raise Unreadable("a <line> outside a <class>")
            number, count = attrs.get("number", ""), attrs.get("hits", "")
            if not (_WHOLE.fullmatch(number) and _WHOLE.fullmatch(count)):
                raise Unreadable("a <line> has no whole-number number/hits")
            lines = self.hits[self.filename]
            lines[int(number)] = max(lines.get(int(number), 0), int(count))

    def end(self, name: str) -> None:
        """Handle an element end."""
        super().end(name)
        if name == "class":
            self.filename = None


def read_rates(path: Path) -> dict[str, str]:
    """Return the root's rates and counts as written; raise Unreadable otherwise."""
    return _read(path, _Root())


def _read(path: Path, root: _Root) -> dict[str, str]:
    """Parse ``path`` into ``root`` and return the root element's fields."""
    with path.open("rb") as handle:
        raw = handle.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise Unreadable(f"larger than {MAX_FILE_BYTES} bytes")
    text = junit_cases.decode_strict(raw)
    inert = _InertDoctype()
    junit_cases.check_prolog(text, inert)
    doctype: Any = _doctype
    parser = junit_cases.safe_parser(root.start, root.end, doctype)
    junit_cases.parse_strict(parser, _blanked(text, inert.spans))
    if root.rates is None:
        raise Unreadable("no <coverage> element")
    return root.rates


def percent(rate: str | None) -> str:
    """Return a rate as a percentage with two decimals, ``absent`` or ``invalid``."""
    if rate is None:
        return "absent"
    if not _RATE.fullmatch(rate):
        return "invalid"
    value = float(rate)
    return f"{value * 100:.2f}" if 0 <= value <= 1 else "invalid"


def _count(attrs: dict[str, str], name: str) -> int:
    """Read an unsigned count, bounding conversion even for untrusted input."""
    value = attrs.get(name, "")
    if not _WHOLE.fullmatch(value):
        raise Unreadable(f"missing or invalid {name}")
    return int(value)


def _rate(attrs: dict[str, str], name: str) -> Decimal:
    """Require a decimal rate in range, without rounding it to a float first."""
    raw = attrs.get(name, "")
    if not _RATE.fullmatch(raw) or Decimal(raw) > 1:
        raise Unreadable(f"missing or invalid {name}")
    return Decimal(raw)


def _check_counts(attrs: dict[str, str], kind: str, rate: Decimal) -> tuple[int, int]:
    """Check a rate against its counts with the producer's rounding precision."""
    valid = _count(attrs, f"{kind}-valid")
    covered = _count(attrs, f"{kind}-covered")
    if covered > valid:
        raise Unreadable(f"{kind}-covered exceeds {kind}-valid")
    if not valid:
        # kcov reports full branch coverage when it instruments no branches.
        if rate != 0 and not (kind == "branches" and rate == 1):
            raise Unreadable(f"invalid rate for zero {kind}")
    elif not _matches_rate(rate, covered, valid):
        raise Unreadable(f"rate disagrees with {kind} counts")
    return valid, covered


def _float32(value: float) -> float:
    """Round to the C float kcov uses for the division before printing %.3f."""
    return float(struct.unpack("f", struct.pack("f", value))[0])


def _matches_rate(rate: Decimal, covered: int, valid: int) -> bool:
    """Allow kcov's float rounding and ratios printed to three or more places."""
    if covered in (0, valid):
        return rate == covered / valid
    # A float division can cross a rounding boundary, e.g. 37925/68767.
    ratio = _float32(_float32(covered) / _float32(valid))
    if rate == Decimal(f"{ratio:.3f}"):
        return True
    # Merged reports use four places. Never widen the tolerance for a
    # short spelling such as "1", which would let 51% read as 100%.
    places = max(3, -int(rate.as_tuple().exponent))
    tolerance = Decimal("0.5").scaleb(-places)
    return abs(rate - Decimal(covered) / valid) <= tolerance


def _kcov_counts(attrs: dict[str, str]) -> tuple[int, int]:
    """Validate the entire kcov root; return its valid and covered lines."""
    line = _rate(attrs, "line-rate")
    branch = _rate(attrs, "branch-rate")
    valid, covered = _check_counts(attrs, "lines", line)
    # v43 writes two constant rate fields instead of a branch count pair.
    # Merged reports omit both counts. When present, check the pair together.
    if "branches-valid" in attrs or "branches-covered" in attrs:
        legacy = (
            "branches-valid" not in attrs
            and attrs.get("branches-covered") == attrs.get("branches-rate") == "1.0"
            and branch == 1
        )
        if not legacy:
            _check_counts(attrs, "branches", branch)
    return valid, covered


class KcovReport(NamedTuple):
    """One validated kcov report: its line counts and every file's line hits."""

    lines_valid: int
    lines_covered: int
    hits: dict[str, dict[int, int]]


def read_kcov(path: Path) -> KcovReport:
    """Read a whole kcov or merged report; raise Unreadable if any part is bad."""
    root = _LineHits()
    valid, covered = _kcov_counts(_read(path, root))
    _check_hits(root, valid, covered)
    return KcovReport(lines_valid=valid, lines_covered=covered, hits=root.hits)


def _check_hits(root: _LineHits, valid: int, covered: int) -> None:
    """Reject inconsistent class totals before either gate can skip or pass."""
    listed = sum(len(lines) for lines in root.hits.values())
    hit = sum(count > 0 for lines in root.hits.values() for count in lines.values())
    if (listed, hit) != (valid, covered):
        raise Unreadable(
            f"root counts {covered} of {valid} lines but the classes {hit} of {listed}",
        )


def kcov_fields(path: Path) -> str:
    """Read the gate's fields, retaining support for a bare legacy root."""
    root = _LineHits()
    attrs = _read(path, root)
    valid, covered = _kcov_counts(attrs)
    if root.has_children:
        _check_hits(root, valid, covered)
    return f"{attrs['line-rate']} {attrs['branch-rate']} {valid} {covered}"


def main(argv: list[str]) -> int:
    """Print the requested rate or kcov fields for one report."""
    kcov = len(argv) == 3 and argv[1] == "--kcov"
    if kcov:
        argv = [argv[0], argv[2]]
    if len(argv) != 2:
        print("usage: cobertura_rates.py [--kcov] <coverage.xml>", file=sys.stderr)
        return 2
    try:
        path = Path(argv[1])
        if kcov:
            print(kcov_fields(path))
        else:
            rates = read_rates(path)
            print(" ".join(percent(rates.get(key)) for key in _ATTRIBUTES))
    except (Unreadable, OSError) as error:
        reason = "cannot be read"
        if isinstance(error, Unreadable):
            reason = safe_name(str(error))
        print(f"Cobertura report unreadable: {reason}", file=sys.stderr)
        print("invalid" if kcov else "invalid invalid")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

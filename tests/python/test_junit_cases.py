# SPDX-License-Identifier: MIT
"""Per-file JUnit parsing, ``scripts/ci/lib/testing/junit_cases.py`` (#1686).

The mapping of test cases to outcomes, the totals check, the narrow pytest
merge, and the two safety layers: the text check before parsing (strict
UTF-8, no NUL byte, no markup declaration in the prolog) and the expat
handlers, each shown to refuse hostile input on its own.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from assertpy import assert_that

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HOSTILE = PROJECT_ROOT / "tests/fixtures/junit/reader"
XML_HEAD = '<?xml version="1.0" encoding="utf-8"?>\n'
OK_CASE = '<testcase classname="t" name="a"/>'
DOCTYPE_SUITE = (
    '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>\n'
    '<testsuite name="s" tests="1"><testcase classname="t" name="&e;"/></testsuite>\n'
)


@pytest.fixture(name="reader", scope="module")
def fixture_reader(load_script: Callable[[str], ModuleType]) -> ModuleType:
    """Load the reader, which loads junit_cases through its sys.path fallback."""
    return load_script("scripts/ci/lib/testing/junit_reader.py")


@pytest.fixture(name="cases", scope="module")
def fixture_cases(reader: ModuleType) -> ModuleType:
    """Return the junit_cases module the reader uses."""
    module: ModuleType = reader.junit_cases
    return module


def _counts(reader: ModuleType, directory: Path, name: str) -> dict[str, int]:
    """Return the counts of one file, failing when it is not readable."""
    result = reader.leg(directory, name)
    assert_that(result["status"]).described_as(result.get("reason")).is_equal_to("ok")
    counts: dict[str, int] = result["counts"]
    return counts


def _expect(passed: int, failed: int, total: int) -> dict[str, int]:
    """Return a counts object without skips or expected failures."""
    return {
        "passed": passed,
        "failed": failed,
        "skipped": 0,
        "xfailed": 0,
        "total": total,
    }


def test_googletest_failures_count_one_failed_test(reader: ModuleType) -> None:
    """Two <failure> elements in one test case (failures="1") are one failed test."""
    counts = _counts(reader, HOSTILE, "googletest-two-failures.xml")
    assert_that(counts).is_equal_to(_expect(passed=1, failed=1, total=2))


def test_failure_and_error_in_one_case_is_one_failed_test(reader: ModuleType) -> None:
    """A case with a <failure> and an <error> is one failed test."""
    counts = _counts(reader, HOSTILE, "failure-and-error.xml")
    assert_that(counts).is_equal_to(_expect(passed=1, failed=1, total=2))


def test_failures_attribute_counting_elements_is_accepted(
    tmp_path: Path,
    reader: ModuleType,
) -> None:
    """failures may count <failure> elements instead of failed cases."""
    case = '<testcase classname="m" name="a"><failure/><failure/></testcase>'
    (tmp_path / "r.xml").write_text(_suite(case, tests=1, failures=2))
    assert_that(_counts(reader, tmp_path, "r.xml")).is_equal_to(_expect(0, 1, 1))


def test_failures_attribute_matching_neither_is_unreadable(
    tmp_path: Path,
    reader: ModuleType,
) -> None:
    """failures equal to neither the failed cases nor the elements is refused."""
    case = '<testcase classname="m" name="a"><failure/><failure/></testcase>'
    (tmp_path / "r.xml").write_text(_suite(case, tests=1, failures=3))
    result = reader.leg(tmp_path, "r.xml")
    assert_that(result["reason"]).contains(
        "failures=3 but the report holds 1 test case(s) with 2 <failure> element(s)",
    )


def _suite(cases: str, **totals: int) -> str:
    """Return a one-suite JUnit document holding ``cases``."""
    attrs = "".join(f' {key}="{value}"' for key, value in totals.items())
    return f'{XML_HEAD}<testsuite name="s"{attrs}>{cases}</testsuite>\n'


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # Real pytest 9.2 output: tests="3" counts both elements, so no merge.
        ("double-fail.xml", _expect(passed=1, failed=2, total=3)),
        # The same pair with tests="2": merged into one failed test.
        ("double-fail-merged.xml", _expect(passed=1, failed=1, total=2)),
        # Two adjacent failures with one id are two tests.
        ("repeated-failures.xml", _expect(passed=1, failed=2, total=3)),
        # Adjacent passes with one id are separate tests too.
        ("repeated-passes.xml", _expect(passed=3, failed=0, total=3)),
    ],
)
def test_only_pytest_teardown_pair_is_merged(
    reader: ModuleType,
    name: str,
    expected: dict[str, int],
) -> None:
    """Only <failure> then same-id <error>-only merges, and only if tests allows it."""
    assert_that(_counts(reader, HOSTILE, name)).is_equal_to(expected)


def test_pair_without_tests_attribute_is_merged(
    tmp_path: Path,
    reader: ModuleType,
) -> None:
    """With no tests attribute, pytest's pair is one test; other repeats are not."""
    cases = (
        '<testcase classname="c" name="a"><failure/></testcase>'
        '<testcase classname="c" name="a"><error/></testcase>'
        '<testcase classname="c" name="a"><error/></testcase>'
        "<testcase/><testcase><failure/></testcase>"
    )
    (tmp_path / "r.xml").write_text(_suite(cases))
    # The pair merges; the third same-id case and the two unnamed ones do not.
    assert_that(_counts(reader, tmp_path, "r.xml")).is_equal_to(_expect(1, 3, 4))


_NESTED_PAIR = (
    '<testcase name="t"><failure/></testcase>'
    '<testcase name="t"><error/></testcase>'
    '<testcase name="p"/>'
)


def test_enclosing_total_counting_a_merged_pair_is_unreadable(
    tmp_path: Path,
    reader: ModuleType,
) -> None:
    """An outer tests that counts both halves of a nested merged pair is refused.

    Accepting it would report one failure where the report declares two.
    """
    inner = f"<testsuite>{_NESTED_PAIR}</testsuite>"
    outer = f'<testsuites tests="3" failures="1" errors="1">{inner}</testsuites>'
    (tmp_path / "r.xml").write_text(f"{XML_HEAD}{outer}\n")
    result = reader.leg(tmp_path, "r.xml")
    assert_that(result["status"]).is_equal_to("unreadable")


@pytest.mark.parametrize(
    ("inner_tests", "outer_tests", "expected"),
    [
        (3, 3, _expect(passed=1, failed=2, total=3)),
        (2, 2, _expect(passed=1, failed=1, total=2)),
        (None, 2, _expect(passed=1, failed=1, total=2)),
    ],
)
def test_enclosing_total_agreeing_with_the_nested_suite_is_counted(
    tmp_path: Path,
    reader: ModuleType,
    inner_tests: int | None,
    outer_tests: int,
    expected: dict[str, int],
) -> None:
    """Outer and nested totals that read the pair the same way are accepted."""
    attr = "" if inner_tests is None else f' tests="{inner_tests}"'
    inner = f"<testsuite{attr}>{_NESTED_PAIR}</testsuite>"
    outer = f'<testsuites tests="{outer_tests}">{inner}</testsuites>'
    (tmp_path / "r.xml").write_text(f"{XML_HEAD}{outer}\n")
    assert_that(_counts(reader, tmp_path, "r.xml")).is_equal_to(expected)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # pytest 9.2.0: a passing call and an expected failure, each followed
        # by pytest.xfail() in teardown; tests="4" for two test cases.
        (
            "pytest-teardown-xfail.xml",
            {"passed": 0, "failed": 0, "skipped": 0, "xfailed": 2, "total": 2},
        ),
        # pytest 9.2.0: both of those beside a pass, a failure, a skip, a plain
        # expected failure, a failed call with a teardown expected failure and
        # pytest's failure-then-teardown-error pair; tests="12" for nine cases.
        (
            "pytest-teardown-xfail-mixed.xml",
            {"passed": 1, "failed": 4, "skipped": 1, "xfailed": 3, "total": 9},
        ),
    ],
)
def test_pytest_teardown_expected_failure_is_read(
    reader: ModuleType,
    name: str,
    expected: dict[str, int],
) -> None:
    """tests may count pytest's teardown expected failures as extra tests (#1832)."""
    assert_that(_counts(reader, HOSTILE, name)).is_equal_to(expected)


def test_pytest_teardown_expected_failure_keeps_the_marker_reason(
    reader: ModuleType,
) -> None:
    """A marked test's own reason wins over its teardown expected failure."""
    result = reader.reasons(HOSTILE / "pytest-teardown-xfail-mixed.xml")
    assert_that(result).is_equal_to(
        {
            "status": "ok",
            "reasons": {
                "test_mixed::test_xfail": "plain xfail",
                "test_mixed::test_body_ok_teardown_xfail": "teardown known bug",
                "test_mixed::test_body_xfail_teardown_xfail": "body bug",
            },
        },
    )


def test_enclosing_total_counting_teardown_expected_failures_is_read(
    tmp_path: Path,
    reader: ModuleType,
) -> None:
    """An enclosing tests that counts the nested suite's extra tests agrees."""
    inner = (HOSTILE / "pytest-teardown-xfail.xml").read_text(encoding="utf-8")
    inner = inner.split("<testsuites", 1)[1].split(">", 1)[1]
    report = f'{XML_HEAD}<testsuites tests="4">{inner}'
    (tmp_path / "r.xml").write_text(report, encoding="utf-8")
    counts = _counts(reader, tmp_path, "r.xml")
    assert_that(counts["xfailed"]).is_equal_to(2)
    assert_that(counts["total"]).is_equal_to(2)


_XFAIL = '<skipped type="pytest.xfail" message="r"/>'
_SKIP = '<skipped type="pytest.skip"/>'
_FAILED_CASE = '<testcase name="t"><failure/></testcase>'
_TEARDOWN_PAIR = f'{_FAILED_CASE}<testcase name="t"><error/></testcase>'


@pytest.mark.parametrize(
    ("report", "message"),
    [
        # One more extra test than there are candidate test cases.
        (
            _suite(
                f'<testcase name="a">{_XFAIL}</testcase>',
                tests=3,
                failures=0,
                errors=0,
                skipped=1,
            ),
            "tests=3 but the report holds 1 test(s)",
        ),
        # Fewer tests than test cases.
        (
            _suite(f'<testcase name="a">{_XFAIL}</testcase>' * 2, tests=1),
            "tests=1 but the report holds 2 test(s)",
        ),
        # The expected failure is not the case's last child.
        (
            _suite(
                f'<testcase name="a">{_XFAIL}<failure/></testcase>',
                tests=2,
                failures=1,
                errors=0,
                skipped=1,
            ),
            "tests=2 but the report holds 1 test(s)",
        ),
        # A plain skip is not an expected failure.
        (
            _suite(
                f'<testcase name="a">{_SKIP}</testcase>',
                tests=2,
                failures=0,
                errors=0,
                skipped=1,
            ),
            "tests=2 but the report holds 1 test(s)",
        ),
        # Extra tests on top of pytest's pair, beyond the candidates.
        (
            _suite(
                f'{_TEARDOWN_PAIR}<testcase name="b">{_XFAIL}</testcase>',
                tests=5,
                failures=1,
                errors=1,
                skipped=1,
            ),
            "tests=5 but the report holds 3 test(s)",
        ),
        # An enclosing suite counting both halves of a pair its nested suite
        # merged, beside a teardown expected failure.
        (
            f'{XML_HEAD}<testsuites tests="3"><testsuite>{_TEARDOWN_PAIR}'
            f'<testcase name="b">{_XFAIL}</testcase></testsuite></testsuites>',
            "tests=3 but the report holds 2 test(s)",
        ),
        # An enclosing suite counting extras its nested suite (no tests) did not.
        (
            f'{XML_HEAD}<testsuites tests="2"><testsuite>'
            f'<testcase name="b">{_XFAIL}</testcase></testsuite></testsuites>',
            "tests=2 but the report holds 1 test(s)",
        ),
        # Fewer extra tests than the cases that can only be teardown expected
        # failures: pytest writes tests="4" for these two.
        (
            _suite(
                f'<testcase name="a">{_XFAIL}{_XFAIL}</testcase>' * 2,
                tests=3,
                failures=0,
                errors=0,
                skipped=4,
            ),
            "tests=3 but the report holds 2 test(s)",
        ),
        # Extra tests with an outcome total that counts cases, not elements:
        # pytest writes skipped="2" for this case.
        (
            _suite(
                f'<testcase name="a">{_XFAIL}{_XFAIL}</testcase>',
                tests=2,
                failures=0,
                errors=0,
                skipped=1,
            ),
            "tests=2 but the report holds 1 test(s)",
        ),
        # Extra tests without the outcome totals pytest always declares.
        (
            _suite(f'<testcase name="a">{_XFAIL}</testcase>' * 2, tests=3),
            "tests=3 but the report holds 2 test(s)",
        ),
        # An enclosing suite leaving out the extras its nested suite counted.
        (
            f'{XML_HEAD}<testsuites tests="1">'
            '<testsuite tests="2" failures="0" errors="0" skipped="1">'
            f'<testcase name="b">{_XFAIL}</testcase></testsuite></testsuites>',
            "tests=1 but the report holds 2 test(s)",
        ),
    ],
)
def test_other_tests_mismatch_stays_unreadable(
    tmp_path: Path,
    reader: ModuleType,
    report: str,
    message: str,
) -> None:
    """Only pytest's teardown expected failures may raise tests (#1832)."""
    (tmp_path / "r.xml").write_text(report, encoding="utf-8")
    result = reader.leg(tmp_path, "r.xml")
    assert_that(result["status"]).is_equal_to("unreadable")
    # The refusal itself is the same; a lone pytest.skip is also named as the
    # likely cause (#1853), no other shape is.
    assert_that(result["reason"]).starts_with(f"r.xml: {message}")
    if _SKIP in report:
        assert_that(result["reason"]).contains(_TEARDOWN_SKIP_CAUSE)
    else:
        assert_that(result["reason"]).ends_with(message)


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("entity-bomb.xml", "DOCTYPE or an entity"),
        ("external-entity.xml", "DOCTYPE or an entity"),
        ("parameter-entity.xml", "DOCTYPE or an entity"),
        ("doctype-after-comment.xml", "DOCTYPE or an entity"),
        ("doctype-after-element-like-comment.xml", "DOCTYPE or an entity"),
        ("other-encoding.xml", "encoding other than UTF-8"),
        ("truncated.xml", "not well-formed"),
        ("undeclared-entity.xml", "not well-formed"),
        ("wrong-root.xml", "is not a test suite"),
        ("case-outside-suite.xml", "outside a <testsuite>"),
        ("totals-disagree.xml", "tests=3 but the report holds 2"),
        # pytest 9.2.0 output with tests raised past the candidates (#1832).
        ("teardown-xfail-one-too-many.xml", "tests=5 but the report holds 2"),
        ("teardown-xfail-mixed-too-many.xml", "tests=14 but the report holds 9"),
        # pytest 9.2.0: pytest.skip() in teardown is not accepted (#1832).
        ("pytest-teardown-skip.xml", "tests=2 but the report holds 1"),
        ("failures-disagree.xml", "failures=0 but the report holds 1"),
        ("count-too-long.xml", "at most nine digits"),
    ],
)
def test_hostile_or_inconsistent_report_is_unreadable(
    reader: ModuleType,
    name: str,
    why: str,
) -> None:
    """Each hostile or inconsistent fixture gives an unreadable leg, never counts."""
    result = reader.leg(HOSTILE, name)
    assert_that(result["status"]).is_equal_to("unreadable")
    assert_that(result["reason"]).contains(why)
    assert_that(result).does_not_contain_key("counts")


#: pytest 9.2 reports of tests whose fixture calls pytest.skip() in teardown
#: (#1853), written by pytest: the file, then the tests it declares and the
#: test cases it holds.
TEARDOWN_SKIP = [
    ("pytest-teardown-skip-pass.xml", 2, 1, ["test_tdskip::test_pass"]),
    ("pytest-teardown-skip-fail.xml", 2, 1, ["test_tdskip::test_fail"]),
    ("pytest-teardown-skip-xfail.xml", 2, 1, ["test_tdskip::test_xfail"]),
    (
        "pytest-teardown-skip-all.xml",
        6,
        3,
        [
            "test_tdskip::test_pass",
            "test_tdskip::test_fail",
            "test_tdskip::test_xfail",
        ],
    ),
]
_TEARDOWN_SKIP_CAUSE = "a pytest.skip() raised in fixture teardown"
_SKIP_CASE = (
    '<testcase classname="t" name="{name}"><failure message="x"/>'
    '<skipped type="pytest.skip" message="teardown skip"/></testcase>'
)


@pytest.mark.parametrize(("name", "declared", "held", "ids"), TEARDOWN_SKIP)
def test_teardown_skip_is_still_refused_and_named(
    reader: ModuleType,
    name: str,
    declared: int,
    held: int,
    ids: list[str],
) -> None:
    """A teardown skip stays unreadable; its reason names the cause and the tests."""
    result = reader.leg(HOSTILE, name)
    assert_that(result["status"]).is_equal_to("unreadable")
    assert_that(result).does_not_contain_key("counts")
    reason = result["reason"]
    assert_that(reason).starts_with(
        f"{name}: tests={declared} but the report holds {held} test(s). ",
    )
    assert_that(reason).contains(_TEARDOWN_SKIP_CAUSE)
    assert_that(reason).contains("count a test twice")
    assert_that(reason).contains(f"Test cases concerned: {', '.join(ids)}.")
    assert_that(reason).ends_with(
        "Move the skip out of teardown, to the test or to fixture setup"
    )
    assert_that(reason).does_not_contain("\n")


def test_teardown_skip_among_other_tests_names_the_certain_cases(
    reader: ModuleType,
) -> None:
    """A mixed report names only what can be a teardown skip, and may be more."""
    result = reader.leg(HOSTILE, "pytest-teardown-skip-mixed.xml")
    assert_that(result["status"]).is_equal_to("unreadable")
    reason = result["reason"]
    assert_that(reason).contains("tests=9 but the report holds 6 test(s)")
    assert_that(reason).contains(
        "Test cases concerned (at least): "
        "test_mixed::test_fail, test_mixed::test_xfail.",
    )
    # A plain skip, a plain pass and a plain failure are not named.
    for plain in ("test_plain_pass", "test_plain_fail", "test_plain_skip"):
        assert_that(reason).does_not_contain(plain)


def test_teardown_skip_ids_are_bounded(reader: ModuleType, tmp_path: Path) -> None:
    """At most five ids are named; the others are counted."""
    names = [f"test_{number}" for number in range(8)]
    body = "".join(_SKIP_CASE.format(name=name) for name in names)
    report = _suite(body, tests=16, failures=8, errors=0, skipped=8)
    (tmp_path / "r.xml").write_text(report, encoding="utf-8")
    reason = reader.leg(tmp_path, "r.xml")["reason"]
    listed = "t::test_0, t::test_1, t::test_2, t::test_3, t::test_4 and 3 more."
    assert_that(reason).contains(f"Test cases concerned: {listed}")
    assert_that(reason).does_not_contain("test_5")
    assert_that(len(reason)).is_less_than(900)


def test_teardown_skip_id_is_made_safe_and_short(
    reader: ModuleType,
    tmp_path: Path,
) -> None:
    """An id with a line break or markup is cut to the safe set; a long one is cut."""
    crafted = "a&#10;::warning::b `x` &lt;img&gt;"
    long_name = "n" * 300
    body = _SKIP_CASE.format(name=crafted) + _SKIP_CASE.format(name=long_name)
    report = _suite(body, tests=4, failures=2, errors=0, skipped=2)
    (tmp_path / "r.xml").write_text(report, encoding="utf-8")
    reason = reader.leg(tmp_path, "r.xml")["reason"]
    assert_that(reason).does_not_contain("\n").does_not_contain("`")
    assert_that(reason).contains("t::a?::warning::b ?x? <img>, t::" + "n" * 57 + ".")


def test_teardown_skip_cause_is_not_guessed_without_a_matching_shape(
    reader: ModuleType,
    tmp_path: Path,
) -> None:
    """The verdict is the same; no cause is named unless the shape fits."""
    plain_skip = (
        '<testcase classname="t" name="a"><skipped type="pytest.skip"/></testcase>'
    )
    path = tmp_path / "r.xml"
    path.write_text(_suite(plain_skip, tests=1, skipped=1, failures=0, errors=0))
    assert_that(reader.leg(tmp_path, "r.xml")["status"]).is_equal_to("ok")
    # Fewer tests than cases, and more extra tests than skips that could be one.
    for tests in (0, 3, 4):
        report = _suite(plain_skip, tests=tests, failures=0, errors=0, skipped=1)
        path.write_text(report, encoding="utf-8")
        result = reader.leg(tmp_path, "r.xml")
        assert_that(result["status"]).is_equal_to("unreadable")
        assert_that(result["reason"]).contains(f"tests={tests} but the report holds 1")
        assert_that(result["reason"]).does_not_contain("pytest.skip()")
    other = reader.leg(HOSTILE, "totals-disagree.xml")
    assert_that(other["reason"]).ends_with("tests=3 but the report holds 2 test(s)")


def test_teardown_expected_failure_is_still_read_beside_the_new_reason(
    reader: ModuleType,
) -> None:
    """A teardown pytest.xfail() stays valid (#1832) and carries no cause."""
    result = reader.leg(HOSTILE, "pytest-teardown-xfail.xml")
    assert_that(result["status"]).is_equal_to("ok")
    assert_that(result).does_not_contain_key("reason")
    assert_that(result["counts"]).is_equal_to(
        {"passed": 0, "failed": 0, "skipped": 0, "xfailed": 2, "total": 2},
    )


def test_passing_calls_with_teardown_xfail_and_skip_name_only_the_skip(
    reader: ModuleType,
    tmp_path: Path,
) -> None:
    """Both teardown outcomes add a test, but only the skip needs moving."""
    cases = (
        '<testcase classname="t" name="x"><skipped type="pytest.xfail"/></testcase>'
        '<testcase classname="t" name="s"><skipped type="pytest.skip"/></testcase>'
    )
    report = _suite(cases, tests=4, failures=0, errors=0, skipped=2)
    (tmp_path / "r.xml").write_text(report, encoding="utf-8")
    result = reader.leg(tmp_path, "r.xml")
    assert_that(result["status"]).is_equal_to("unreadable")
    assert_that(result["reason"]).contains(
        _TEARDOWN_SKIP_CAUSE, "t::s."
    ).does_not_contain("t::x")


def test_teardown_expected_failure_cannot_hide_a_teardown_skip(
    reader: ModuleType,
    tmp_path: Path,
) -> None:
    """One teardown xfail and one teardown skip raise tests by two: refused."""
    xfail_case = (
        '<testcase classname="t" name="x"><failure message="x"/>'
        '<skipped type="pytest.xfail" message="known"/></testcase>'
    )
    skip_case = _SKIP_CASE.format(name="s")
    report = _suite(xfail_case + skip_case, tests=4, failures=2, errors=0, skipped=2)
    (tmp_path / "r.xml").write_text(report, encoding="utf-8")
    result = reader.leg(tmp_path, "r.xml")
    assert_that(result["status"]).is_equal_to("unreadable")
    assert_that(result["reason"]).contains("tests=4 but the report holds 2 test(s)")
    assert_that(result["reason"]).contains("Test cases concerned (at least): t::s.")


#: Files that are not UTF-8 text, built here: a committed copy would not be
#: valid UTF-8 and breaks tools that read the diff as text.
NOT_UTF8 = {
    "invalid UTF-8 byte": (
        XML_HEAD.encode() + b'<testsuite><testcase name="calf\xe9"/></testsuite>',
        "not UTF-8 (byte",
    ),
    "UTF-16 with a byte-order mark": (
        (XML_HEAD + DOCTYPE_SUITE).encode("utf-16"),
        "NUL byte",
    ),
    "UTF-16 LE without a byte-order mark": (
        DOCTYPE_SUITE.encode("utf-16-le"),
        "NUL byte",
    ),
    "UTF-16 BE without a byte-order mark": (
        DOCTYPE_SUITE.encode("utf-16-be"),
        "NUL byte",
    ),
    "UTF-32 without a byte-order mark": (
        DOCTYPE_SUITE.encode("utf-32-le"),
        "NUL byte",
    ),
}


@pytest.mark.parametrize("label", sorted(NOT_UTF8))
def test_text_that_is_not_utf8_is_refused_before_parsing(
    cases: ModuleType,
    label: str,
) -> None:
    """The first layer alone refuses every non-UTF-8 form, BOM or not."""
    raw, why = NOT_UTF8[label]
    with pytest.raises(cases.Unreadable, match=why.replace("(", r"\(")):
        cases.check_text(raw)


@pytest.mark.parametrize("label", sorted(NOT_UTF8))
def test_text_that_is_not_utf8_gives_an_unreadable_leg(
    tmp_path: Path,
    reader: ModuleType,
    label: str,
) -> None:
    """End to end, a non-UTF-8 report is unreadable and never counted."""
    (tmp_path / "r.xml").write_bytes(NOT_UTF8[label][0])
    assert_that(reader.leg(tmp_path, "r.xml")["status"]).is_equal_to("unreadable")


@pytest.mark.parametrize(
    "prolog",
    [
        "<!DOCTYPE t>",
        "  <!doctype t>",
        "<!-- <a --><!DOCTYPE t>",
        "<?pi <b ?><!ENTITY e 'x'>",
        "<?xml-stylesheet href='a'?>\n<!-- c -->\n<!DOCTYPE t>",
    ],
)
def test_prolog_scan_alone_refuses_declarations(cases: ModuleType, prolog: str) -> None:
    """Layer 1 skips comments and processing instructions, then finds the DOCTYPE."""
    raw = (XML_HEAD + prolog + "\n" + _suite(OK_CASE).removeprefix(XML_HEAD)).encode()
    with pytest.raises(cases.Unreadable, match="DOCTYPE or an entity"):
        cases.check_text(raw)


def test_prolog_scan_reads_past_a_byte_order_mark(cases: ModuleType) -> None:
    """A UTF-8 byte-order mark before the declaration does not hide a DOCTYPE."""
    raw = ("\ufeff" + XML_HEAD + "<!DOCTYPE t>\n").encode() + b"<testsuite/>"
    with pytest.raises(cases.Unreadable, match="DOCTYPE or an entity"):
        cases.check_text(raw)


@pytest.mark.parametrize(
    "name",
    [
        "entity-bomb.xml",
        "external-entity.xml",
        "parameter-entity.xml",
        "doctype-after-element-like-comment.xml",
    ],
)
def test_parser_handlers_refuse_entities_without_the_text_check(
    cases: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    """With layer 1 switched off, the expat handlers still stop the parse."""
    monkeypatch.setattr(cases, "check_text", lambda _raw: None)
    with pytest.raises(cases.Unreadable, match="DOCTYPE or an entity"):
        cases.read_report(HOSTILE / name, [10])


def test_oversized_file_is_unreadable(
    tmp_path: Path,
    reader: ModuleType,
    cases: ModuleType,
) -> None:
    """A file one byte over the per-file limit is not parsed."""
    body = _suite(OK_CASE, tests=1)
    filler = "x" * (cases.MAX_FILE_BYTES + 1 - len(body) - len("<!---->\n"))
    big = tmp_path / "big.xml"
    big.write_text(body.replace("<testsuite ", f"<!--{filler}-->\n<testsuite ", 1))
    assert_that(big.stat().st_size).is_equal_to(cases.MAX_FILE_BYTES + 1)
    reason = f"big.xml: larger than {cases.MAX_FILE_BYTES} bytes"
    assert_that(reader.leg(tmp_path, "big.xml")).is_equal_to(
        {"status": "unreadable", "reason": reason},
    )


def test_one_hundred_thousand_cases_are_unreadable(
    tmp_path: Path,
    reader: ModuleType,
    cases: ModuleType,
) -> None:
    """100,000 test cases are over the test-case limit."""
    count = 100_000
    (tmp_path / "many.xml").write_text(_suite(OK_CASE * count, tests=count))
    result = reader.leg(tmp_path, "many.xml")
    assert_that(result["status"]).is_equal_to("unreadable")
    assert_that(result["reason"]).contains(f"more than {cases.MAX_CASES} test cases")


def test_cases_at_the_limit_are_counted(
    tmp_path: Path,
    reader: ModuleType,
    cases: ModuleType,
) -> None:
    """Exactly the test-case limit, split over two files, is still counted."""
    half = cases.MAX_CASES // 2
    body = "".join(f'<testcase classname="t" name="c{i}"/>' for i in range(half))
    for name in ("a.xml", "b.xml"):
        (tmp_path / name).write_text(_suite(body, tests=half), encoding="utf-8")
    assert_that(_counts(reader, tmp_path, "*.xml")["passed"]).is_equal_to(2 * half)


def test_deep_nesting_is_unreadable(
    tmp_path: Path,
    reader: ModuleType,
    cases: ModuleType,
) -> None:
    """Elements nested past the depth limit stop the parse."""
    depth = cases.MAX_DEPTH + 5
    (tmp_path / "deep.xml").write_text("<testsuite>" * depth + "</testsuite>" * depth)
    result = reader.leg(tmp_path, "deep.xml")
    assert_that(result["reason"]).contains(f"nested deeper than {cases.MAX_DEPTH}")


def test_long_reason_is_cut_one_past_the_contract(
    tmp_path: Path,
    reader: ModuleType,
) -> None:
    """A reason keeps 501 characters, so the 500-character cut adds its ellipsis."""
    skipped = '<skipped type="pytest.xfail" message="' + "r" * 5000 + '"/>'
    case = f'<testcase classname="m" name="a">{skipped}</testcase>'
    (tmp_path / "r.xml").write_text(_suite(case, tests=1, skipped=1))
    entry = reader.leg(tmp_path, "r.xml")["expected_failures"][0]
    assert_that(entry["reason"]).is_length(501)


@pytest.mark.parametrize(
    "document",
    [
        '<testsuite name="&r;s" tests="1"><testcase name="a"/></testsuite>',
        '<testsuite name="s" tests="&r;1"><testcase name="a"/></testsuite>',
        '<testsuite name="s" tests="1"><testcase name="&r;"/></testsuite>',
    ],
)
def test_undeclared_entity_in_an_attribute_is_unreadable(
    cases: ModuleType,
    tmp_path: Path,
    document: str,
) -> None:
    """With no DOCTYPE allowed, expat refuses ``&r;`` in an attribute too.

    The Cobertura reader allows one inert DOCTYPE and had to blank it to get
    this behaviour (#1692 second review); the JUnit reader never had a DTD.
    """
    report = tmp_path / "junit.xml"
    report.write_text(f'<?xml version="1.0"?>\n{document}\n', encoding="utf-8")
    with pytest.raises(cases.Unreadable, match="not well-formed XML"):
        cases.read_report(report, [10])

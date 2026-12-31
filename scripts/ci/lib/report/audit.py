# SPDX-License-Identifier: MIT
"""The results document of an audit, ``results.v1``, checked with its schema (#2123)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

SCHEMA = Path(__file__).resolve().parents[4] / "schemas" / "results.v1.json"
#: The scripts that still write it. No test run is among them.
WRITERS = ("run-lintro-audit",)
KINDS: dict[str, Any] = {"object": dict, "array": list, "string": str, "integer": int}
ABOUT = {"$schema", "$id", "$defs", "title", "description"}
CHECKED = {
    *("type", "required", "additionalProperties", "properties", "items", "enum"),
    *("minimum", "minLength", "maxLength", "pattern", "$ref"),
}


def passed(path: Path) -> bool | str:
    """Return whether an audit passed, or why the document cannot be used."""
    try:
        data = json.loads(path.read_bytes())
        schema = json.loads(SCHEMA.read_bytes())
    except (OSError, ValueError, RecursionError):
        return "it is no results document that can be read"
    if wrong := broken(data, schema, schema):
        return f"it is no results document of an audit: {wrong}"
    if data["source"]["runner"] not in WRITERS:
        return "it is no results document of an audit, but of an old test run"
    failed = data["counts"]["failed"] > 0
    return data["status"] in ("passed", "no-tests") and not failed


def broken(value: Any, rule: dict[str, Any], schema: dict[str, Any]) -> str:
    """Say how a value breaks a rule of the schema, or return an empty text."""
    if "$ref" in rule:
        rule = schema["$defs"][rule["$ref"].rpartition("/")[2]]
    if unknown := rule.keys() - CHECKED - ABOUT:
        return f"its schema has {', '.join(sorted(unknown))}, which nobody checks"
    if not isinstance(value, KINDS[rule["type"]]) or isinstance(value, bool):
        return f"{str(value)[:40]!r} is no {rule['type']}"
    parts: list[tuple[Any, Any]] = []
    why = ""
    if isinstance(value, list):
        parts = [(one, rule["items"]) for one in value]
    elif isinstance(value, dict):
        known = rule["properties"]
        gone = [name for name in rule.get("required", ()) if name not in value]
        more = sorted(value.keys() - known.keys())
        why = f"{gone[0]} is missing" if gone else ""
        why = why or (f"{more[0]} does not belong there" if more else "")
        parts = [(one, known.get(name)) for name, one in value.items()]
    else:
        why = _plain(value, rule)
    return why or next(filter(None, (broken(*part, schema) for part in parts)), "")


def _plain(value: str | int, rule: dict[str, Any]) -> str:
    """Say how a text or a number breaks its rule."""
    if value not in rule.get("enum", [value]):
        return f"{value!r} is none of {', '.join(rule['enum'])}"
    if isinstance(value, int):
        least = rule.get("minimum", value)
        return f"{value} is less than {least}" if value < least else ""
    long = rule.get("minLength", 0) <= len(value) <= rule.get("maxLength", len(value))
    fits = long and re.search(rule.get("pattern", ""), value)
    return "" if fits else f"{value[:40]!r} is wrong"

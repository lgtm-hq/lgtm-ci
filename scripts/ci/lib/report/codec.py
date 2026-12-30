# SPDX-License-Identifier: MIT
"""Read and write results.v2 strictly, and derive its JSON Schema (#2123).

Reading refuses what the model does not allow and names the place, such as
``$.tests.counts.failed``. Unknown fields are ignored, so a later release can
add one without breaking this reader.
"""

from __future__ import annotations

import json
import re
from dataclasses import MISSING, Field, fields, is_dataclass
from functools import lru_cache
from types import NoneType
from typing import Any, NoReturn, get_args, get_origin, get_type_hints

from .declare import Say, Word
from .model import Record

MAX_BYTES = 8 * 1024 * 1024
SCHEMA_ID = "https://github.com/lgtm-hq/lgtm-ci/schemas/results.v2.json"
NOTHING = Say("")
JSON_NAMES = {
    str: "text",
    int: "a whole number",
    bool: "true or false",
    float: "a decimal number",
    dict: "an object",
    list: "a list",
    NoneType: "null",
}


class RecordError(ValueError):
    """A record that is not results.v2; the message names the place."""


def loads(text: str | bytes) -> Record:
    """Read a record.

    Args:
        text: The content of a results.v2 file.

    Returns:
        The record.

    Raises:
        RecordError: When it is too large, no JSON or no valid record.
    """
    return build(parse(text))


def parse(text: str | bytes) -> Any:
    """Read JSON strictly: bounded, UTF-8, no repeated key, no NaN."""
    raw = text.encode("utf-8", "surrogatepass") if isinstance(text, str) else text
    if len(raw) > MAX_BYTES:
        raise RecordError(f"the record is larger than {MAX_BYTES} bytes")
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_constant=_no_constant,
        )
    except RecordError:
        raise
    except (ValueError, RecursionError) as error:
        raise RecordError(f"the record is not readable JSON: {error}") from error


def build(value: Any) -> Record:
    """Turn parsed JSON into a record, or raise RecordError."""
    record: Record = _read(Record, value, NOTHING, "$")
    return record


def dumps(record: Record) -> str:
    """Write a record; one that breaks a limit is refused, not written."""
    value = plain(record)
    build(value)
    text = json.dumps(value, indent=2) + "\n"
    if len(text) > MAX_BYTES:
        raise RecordError(f"the record is larger than {MAX_BYTES} bytes")
    return text


def plain(value: Any) -> Any:
    """Return the JSON form of a value of the model, without absent fields."""
    if is_dataclass(value):
        return {
            item.name: plain(getattr(value, item.name))
            for item in fields(value)
            if item.default is MISSING or getattr(value, item.name) not in (None, ())
        }
    if isinstance(value, tuple):
        return [plain(item) for item in value]
    return str(value) if isinstance(value, Word) else value


def schema() -> dict[str, Any]:
    """Return the JSON Schema of the record, derived from the model."""
    definitions: dict[str, Any] = {}
    _describe(Record, NOTHING, definitions)
    root = definitions.pop(Record.__name__)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_ID,
        "title": "lgtm-ci results contract v2",
        **root,
        "description": "Generated from scripts/ci/lib/report/model.py by "
        "scripts/ci/lib/report/generate.py. One record per job. Readers "
        "ignore unknown fields. The model also refuses contradictory values, "
        "which a schema cannot say (docs/contract/results-v2.md).",
        "$defs": dict(sorted(definitions.items())),
    }


def _read(kind: Any, value: Any, limits: Say, path: str) -> Any:
    """Read one value as the given type of the model."""
    kind = _present(kind)
    if get_origin(kind) is tuple:
        _expect(value, list, path)
        if len(value) > limits.items:
            _fail(path, f"more than {limits.items} entries")
        inner = get_args(kind)[0]
        return tuple(
            _read(inner, item, limits, f"{path}[{index}]")
            for index, item in enumerate(value)
        )
    if is_dataclass(kind):
        return _read_object(kind, value, path)
    if issubclass(kind, Word):
        _expect(value, str, path)
        if value not in list(kind):
            _fail(path, f"must be one of {', '.join(kind)}")
        return kind(value)
    _expect(value, kind, path)
    if kind is int and not limits.min <= value <= limits.max:
        _fail(path, f"must be from {limits.min} to {limits.max}")
    if kind is str:
        if not 1 <= len(value) <= limits.max:
            _fail(path, f"must have 1 to {limits.max} characters")
        if re.search("[\ud800-\udfff]", value):
            _fail(path, "holds half a surrogate pair, which no file can hold")
        if limits.pattern and not re.fullmatch(limits.pattern, value):
            _fail(path, f"must match {limits.pattern}")
    return value


def _read_object(kind: Any, value: Any, path: str) -> Any:
    """Read an object as a dataclass; unknown fields are ignored."""
    _expect(value, dict, path)
    hints = _hints(kind)
    found = {}
    for item in fields(kind):
        if item.name in value:
            inner, limits = get_args(hints[item.name])
            place = f"{path}.{item.name}"
            found[item.name] = _read(inner, value[item.name], limits, place)
        elif item.default is MISSING:
            _fail(path, f"{item.name} is missing")
    try:
        return kind(**found)
    except ValueError as error:
        raise RecordError(f"{path}: {error}") from error


def _describe(kind: Any, limits: Say, definitions: dict[str, Any]) -> dict[str, Any]:
    """Return the schema of a type; objects and enumerations go to $defs."""
    kind = _present(kind)
    if get_origin(kind) is tuple:
        inner = _describe(get_args(kind)[0], limits, definitions)
        return {"type": "array", "maxItems": limits.items, "items": inner}
    if kind is int:
        low, high = limits.min, limits.max
        return {"type": "integer", "minimum": low, "maximum": high}
    if kind is str:
        text = {"type": "string", "minLength": 1, "maxLength": limits.max}
        if limits.pattern:
            # In some engines "$" also fits before a last line break.
            text["pattern"] = f"^({limits.pattern})$(?!\\n)"
        return text
    name = kind.__name__
    if name not in definitions:
        about = (kind.__doc__ or "").strip().partition("\n")[0]
        definitions[name] = {"description": about}
        if is_dataclass(kind):
            definitions[name] |= _describe_object(kind, definitions)
        else:
            definitions[name] |= {"type": "string", "enum": [str(v) for v in kind]}
    return {"$ref": f"#/$defs/{name}"}


def _describe_object(kind: Any, definitions: dict[str, Any]) -> dict[str, Any]:
    """Return the schema of a dataclass."""
    hints = _hints(kind)
    items: tuple[Field[Any], ...] = fields(kind)
    return {
        "type": "object",
        "required": [item.name for item in items if item.default is MISSING],
        "properties": {
            item.name: {
                "description": says.about,
                **_describe(inner, says, definitions),
            }
            for item in items
            for inner, says in [get_args(hints[item.name])]
        },
    }


@lru_cache(maxsize=None)
def _hints(kind: Any) -> dict[str, Any]:
    """Return the annotated types of a class; working them out is slow."""
    return get_type_hints(kind, include_extras=True)


def _present(kind: Any) -> Any:
    """Return the type without its None."""
    kinds = [item for item in get_args(kind) if item is not NoneType]
    return kinds[0] if NoneType in get_args(kind) else kind


def _expect(value: Any, kind: type, path: str) -> None:
    """Refuse a value of another JSON type; true is no number."""
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        got = JSON_NAMES.get(type(value), type(value).__name__)
        _fail(path, f"expected {JSON_NAMES[kind]}, got {got}")


def _fail(path: str, why: str) -> NoReturn:
    """Raise the error for one place in the record."""
    raise RecordError(f"{path}: {why}")


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build an object and refuse a repeated key."""
    found = dict(pairs)
    if len(found) < len(pairs):
        raise RecordError("the record repeats a key in one object")
    return found


def _no_constant(name: str) -> NoReturn:
    """Refuse NaN and Infinity, which JSON does not have."""
    raise RecordError(f"the record holds {name}, which is not JSON")

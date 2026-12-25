# Generated from shared/ltcore/schema.py by tools/sync_shared.py. Edit the source.
# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""JSON Schema validation with the standard library, for the schemas in shared/schemas.

``iter_errors(schema, doc)`` yields the errors, messages and paths that python-jsonschema's
Draft202012Validator gives for the keywords below. ``check_schema`` raises SchemaError on any
other keyword, type, format or non-local $ref, so a new keyword cannot pass unchecked.
"""
from __future__ import annotations

import datetime as dt
import re

NEEDS = []

# Read by people, editors or config.py; they assert nothing here.
ANNOTATIONS = {"$schema", "$id", "$defs", "title", "description", "default",
               "x-path", "x-regex", "x-unique", "x-redact"}
SUBSCHEMA = {"items", "additionalProperties", "not", "if", "then", "else"}
SUBSCHEMA_LIST = {"allOf", "anyOf", "oneOf"}
SUBSCHEMA_MAP = {"properties", "patternProperties", "$defs"}
# date-time and uri are accepted and not asserted, as before. validate.scan_timestamps
# checks timestamps.
FORMATS = {"date", "date-time", "uri"}
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class SchemaError(ValueError):
    """The schema uses something this validator does not implement."""


class Error:
    """One violation: ``message``, ``validator`` (the keyword) and ``absolute_path``."""

    __slots__ = ("message", "validator", "absolute_path")

    def __init__(self, message, validator, path):
        self.message, self.validator, self.absolute_path = message, validator, path


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "number": _number,
    "integer": lambda v: _number(v) and (isinstance(v, int) or v.is_integer()),
}


def equal(a, b):
    """JSON equality: true is not 1, and 1 equals 1.0."""
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(equal, a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def _unique(items):
    if all(isinstance(v, str) for v in items):
        return len(set(items)) == len(items)
    return not any(equal(a, b) for i, a in enumerate(items) for b in items[:i])


def _resolve(root, ref):
    if not isinstance(ref, str) or not (ref == "#" or ref.startswith("#/")):
        raise SchemaError(f"unsupported $ref {ref!r}; only local #/ references work")
    node = root
    for part in ref.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise SchemaError(f"$ref {ref!r} does not resolve")
        node = node[part]
    return node


def check_schema(schema, root=None, where="#"):
    """Raise SchemaError at the first keyword, type, format or $ref with no implementation."""
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        raise SchemaError(f"{where}: a schema must be an object or a boolean")
    root = schema if root is None else root
    for key, value in schema.items():
        at = f"{where}/{key}"
        if key in SUBSCHEMA:
            check_schema(value, root, at)
        elif key in SUBSCHEMA_LIST:
            for i, sub in enumerate(value):
                check_schema(sub, root, f"{at}/{i}")
        elif key in SUBSCHEMA_MAP:
            for name, sub in value.items():
                check_schema(sub, root, f"{at}/{name}")
        elif key == "$ref":
            _resolve(root, value)
        elif key == "type":
            for name in [value] if isinstance(value, str) else value:
                if name not in TYPES:
                    raise SchemaError(f"{at}: unsupported type {name!r}")
        elif key == "format":
            if value not in FORMATS:
                raise SchemaError(f"{at}: unsupported format {value!r}")
        elif key not in ANNOTATIONS and key not in CHECKS:
            raise SchemaError(f"{at}: unsupported keyword {key!r}")


# Each check gets (value, doc, schema, root, path) and yields (or returns) errors.
# A message alone becomes an Error at the current path.

def _type(value, doc, *_):
    names = [value] if isinstance(value, str) else value
    if not any(TYPES[n](doc) for n in names):
        yield f"{doc!r} is not of type {', '.join(map(repr, names))}"


def _properties(value, doc, schema, root, path):
    if isinstance(doc, dict):
        for name, sub in value.items():
            if name in doc:
                yield from _errors(sub, doc[name], root, path + (name,))


def _pattern_properties(value, doc, schema, root, path):
    if isinstance(doc, dict):
        for pattern, sub in value.items():
            for name in doc:
                if re.search(pattern, name):
                    yield from _errors(sub, doc[name], root, path + (name,))


def _additional(value, doc, schema, root, path):
    if value is True or not isinstance(doc, dict):
        return
    known, patterns = schema.get("properties", ()), schema.get("patternProperties", ())
    extras = [k for k in doc if k not in known and not any(re.search(p, k) for p in patterns)]
    if isinstance(value, dict):
        for name in extras:
            yield from _errors(value, doc[name], root, path + (name,))
    elif extras:
        names = ", ".join(map(repr, sorted(extras)))
        one = len(extras) == 1
        if "patternProperties" in schema:
            yield (f"{names} {'does' if one else 'do'} not match any of the regexes: "
                   f"{', '.join(map(repr, sorted(patterns)))}")
        else:
            yield (f"Additional properties are not allowed ({names} "
                   f"{'was' if one else 'were'} unexpected)")


def _items(value, doc, schema, root, path):
    if isinstance(doc, list):
        for i, item in enumerate(doc):
            yield from _errors(value, item, root, path + (i,))


def _required(value, doc, *_):
    if isinstance(doc, dict):
        for name in value:
            if name not in doc:
                yield f"{name!r} is a required property"


def _dependent_required(value, doc, *_):
    if isinstance(doc, dict):
        for name, needed in value.items():
            for other in needed if name in doc else ():
                if other not in doc:
                    yield f"{other!r} is a dependency of {name!r}"


def _enum(value, doc, *_):
    if not any(equal(v, doc) for v in value):
        yield f"{doc!r} is not one of {value!r}"


def _const(value, doc, *_):
    if not equal(value, doc):
        yield f"{value!r} was expected"


def _pattern(value, doc, *_):
    if isinstance(doc, str) and not re.search(value, doc):
        yield f"{doc!r} does not match {value!r}"


def _format(value, doc, *_):
    if value == "date" and isinstance(doc, str):
        try:
            ok = DATE.fullmatch(doc) and dt.date.fromisoformat(doc)
        except ValueError:
            ok = False
        if not ok:
            yield f"{doc!r} is not a {value!r}"


def _least(kind):
    def check(value, doc, *_):
        if isinstance(doc, kind) and len(doc) < value:
            yield f"{doc!r} {'should be non-empty' if value == 1 else 'is too short'}"
    return check


def _most(kind):
    def check(value, doc, *_):
        if isinstance(doc, kind) and len(doc) > value:
            yield f"{doc!r} {'is expected to be empty' if value == 0 else 'is too long'}"
    return check


def _unique_items(value, doc, *_):
    if value and isinstance(doc, list) and not _unique(doc):
        yield f"{doc!r} has non-unique elements"


def _minimum(value, doc, *_):
    if _number(doc) and doc < value:
        yield f"{doc!r} is less than the minimum of {value!r}"


def _maximum(value, doc, *_):
    if _number(doc) and doc > value:
        yield f"{doc!r} is greater than the maximum of {value!r}"


def _exclusive_minimum(value, doc, *_):
    if _number(doc) and doc <= value:
        yield f"{doc!r} is less than or equal to the minimum of {value!r}"


def _all_of(value, doc, schema, root, path):
    for sub in value:
        yield from _errors(sub, doc, root, path)


def _any_of(value, doc, schema, root, path):
    if not any(_valid(sub, doc, root) for sub in value):
        yield f"{doc!r} is not valid under any of the given schemas"


def _one_of(value, doc, schema, root, path):
    good = [sub for sub in value if _valid(sub, doc, root)]
    if not good:
        yield f"{doc!r} is not valid under any of the given schemas"
    elif len(good) > 1:
        # python-jsonschema names the first match last.
        yield f"{doc!r} is valid under each of {', '.join(map(repr, good[1:] + good[:1]))}"


def _not(value, doc, schema, root, path):
    if _valid(value, doc, root):
        yield f"{doc!r} should not be valid under {value!r}"


def _if(value, doc, schema, root, path):
    branch = "then" if _valid(value, doc, root) else "else"
    if branch in schema:
        yield from _errors(schema[branch], doc, root, path)


def _ref(value, doc, schema, root, path):
    yield from _errors(_resolve(root, value), doc, root, path)


CHECKS = {
    "$ref": _ref, "type": _type, "enum": _enum, "const": _const,
    "properties": _properties, "patternProperties": _pattern_properties,
    "additionalProperties": _additional, "required": _required,
    "dependentRequired": _dependent_required, "items": _items,
    "minItems": _least(list), "maxItems": _most(list), "uniqueItems": _unique_items,
    "minLength": _least(str), "maxLength": _most(str), "pattern": _pattern, "format": _format,
    "minimum": _minimum, "maximum": _maximum, "exclusiveMinimum": _exclusive_minimum,
    "allOf": _all_of, "anyOf": _any_of, "oneOf": _one_of, "not": _not, "if": _if,
}


def _errors(schema, doc, root, path):
    if schema is True:
        return
    if schema is False:
        yield Error(f"False schema does not allow {doc!r}", None, path)
        return
    for key, value in schema.items():
        check = CHECKS.get(key)
        if check is not None:
            for e in check(value, doc, schema, root, path):
                yield Error(e, key, path) if isinstance(e, str) else e


def _valid(schema, doc, root):
    return next(_errors(schema, doc, root, ()), None) is None


def iter_errors(schema, doc):
    """Every violation, sorted by path like the reports print them."""
    check_schema(schema)
    return sorted(_errors(schema, doc, schema, ()), key=lambda e: [str(p) for p in e.absolute_path])

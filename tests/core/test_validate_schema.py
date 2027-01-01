# SPDX-FileCopyrightText: 2026 dorsaltegmentum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ltcore.schema: supported keywords, recorded results, and parity with python-jsonschema."""
from __future__ import annotations

import copy
import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

from ltcore import schema as js
from ltcore import validate

REPO = Path(__file__).resolve().parents[2]
SCHEMAS = {p.name: json.loads(p.read_text(encoding="utf-8"))
           for p in sorted((REPO / "shared" / "schemas").glob("*.schema.json"))}
FIXTURES = [(p, validate.infer_schema(p)) for p in sorted((REPO / "tests" / "fixtures").rglob("*.json"))
            if validate.infer_schema(p)]


def found(schema, doc):
    return [(list(e.absolute_path), e.validator, e.message) for e in js.iter_errors(schema, doc)]


@pytest.mark.parametrize("name", SCHEMAS)
def test_every_shipped_schema_is_implemented(name):
    js.check_schema(SCHEMAS[name])


def test_all_ten_schemas_are_walked():
    assert len(SCHEMAS) == 10


@pytest.mark.parametrize("schema, text", [
    ({"properties": {"a": {"multipleOf": 2}}}, "#/properties/a/multipleOf: unsupported keyword"),
    ({"$defs": {"x": {"contains": {}}}}, "#/$defs/x/contains"),
    ({"anyOf": [{}, {"if": {"minProperties": 1}}]}, "#/anyOf/1/if/minProperties"),
    ({"patternProperties": {"^a": {"typo": 1}}}, "#/patternProperties/^a/typo"),
    ({"additionalProperties": {"prefixItems": []}}, "#/additionalProperties/prefixItems"),
    ({"format": "email"}, "unsupported format 'email'"),
    ({"type": ["string", "date"]}, "unsupported type 'date'"),
    ({"$ref": "other.json#/x"}, "only local"),
    ({"$ref": "#/$defs/gone"}, "does not resolve"),
    ({"items": 3}, "#/items: a schema must be"),
])
def test_unimplemented_schema_parts_raise_even_when_unreached(schema, text):
    with pytest.raises(js.SchemaError) as e:
        js.iter_errors(schema, None)
    assert text in str(e.value)


def test_validate_exits_3_on_an_unimplemented_keyword(tmp_path):
    (tmp_path / "run.schema.json").write_text('{"multipleOf": 2}', encoding="utf-8", newline="\n")
    res = validate.validate_doc({}, "run", schemas_dir=tmp_path)
    assert res.exit_code == 3 and "unsupported keyword 'multipleOf'" in res.fatal


# (schema, document, [(path, keyword, message)]), recorded from python-jsonschema 4.x.
CASES = [
    ({"type": "integer"}, True, [([], "type", "True is not of type 'integer'")]),
    ({"type": "integer"}, 1.0, []),
    ({"type": "number"}, False, [([], "type", "False is not of type 'number'")]),
    ({"type": ["string", "null"]}, 1, [([], "type", "1 is not of type 'string', 'null'")]),
    ({"const": 1}, True, [([], "const", "1 was expected")]),
    ({"const": [1, {"a": 0}]}, [1.0, {"a": 0}], []),
    ({"enum": [0, "a"]}, False, [([], "enum", "False is not one of [0, 'a']")]),
    ({"additionalProperties": False}, {"b": 1, "a": 2},
     [([], "additionalProperties",
       "Additional properties are not allowed ('a', 'b' were unexpected)")]),
    ({"properties": {"a": {}}, "additionalProperties": False}, {"a": 1, "b": 1},
     [([], "additionalProperties", "Additional properties are not allowed ('b' was unexpected)")]),
    ({"patternProperties": {"^x": {"type": "string"}}, "additionalProperties": False},
     {"x1": 1, "y": 2},
     [([], "additionalProperties", "'y' does not match any of the regexes: '^x'"),
      (["x1"], "type", "1 is not of type 'string'")]),
    ({"additionalProperties": {"type": "string"}}, {"k": 1},
     [(["k"], "type", "1 is not of type 'string'")]),
    ({"required": ["a", "b"]}, {}, [([], "required", "'a' is a required property"),
                                    ([], "required", "'b' is a required property")]),
    ({"dependentRequired": {"a": ["b"]}}, {"a": 1},
     [([], "dependentRequired", "'b' is a dependency of 'a'")]),
    ({"items": {"minimum": 0, "maximum": 5, "exclusiveMinimum": 0}}, [0, 9, -1, True],
     [([0], "exclusiveMinimum", "0 is less than or equal to the minimum of 0"),
      ([1], "maximum", "9 is greater than the maximum of 5"),
      ([2], "minimum", "-1 is less than the minimum of 0"),
      ([2], "exclusiveMinimum", "-1 is less than or equal to the minimum of 0")]),
    ({"minItems": 1}, [], [([], "minItems", "[] should be non-empty")]),
    ({"minItems": 2}, [1], [([], "minItems", "[1] is too short")]),
    ({"maxItems": 1}, [1, 2], [([], "maxItems", "[1, 2] is too long")]),
    ({"uniqueItems": True}, [1, True, "1"], []),
    ({"uniqueItems": True}, [{"a": 1}, {"a": 1.0}],
     [([], "uniqueItems", "[{'a': 1}, {'a': 1.0}] has non-unique elements")]),
    ({"minLength": 1}, "", [([], "minLength", "'' should be non-empty")]),
    ({"maxLength": 1}, "ab", [([], "maxLength", "'ab' is too long")]),
    ({"pattern": "^a"}, "ba", [([], "pattern", "'ba' does not match '^a'")]),
    ({"format": "date"}, "2001-02-30", [([], "format", "'2001-02-30' is not a 'date'")]),
    ({"format": "date"}, "20260228", [([], "format", "'20260228' is not a 'date'")]),
    ({"format": "date-time"}, "soon", []),
    ({"anyOf": [{"type": "string"}, {"minimum": 3}]}, 1,
     [([], "anyOf", "1 is not valid under any of the given schemas")]),
    ({"oneOf": [{"type": "integer"}, {"minimum": 1}]}, 2,
     [([], "oneOf", "2 is valid under each of {'minimum': 1}, {'type': 'integer'}")]),
    ({"oneOf": [{"type": "string"}]}, 2,
     [([], "oneOf", "2 is not valid under any of the given schemas")]),
    ({"not": {"required": ["a"]}}, {"a": 1},
     [([], "not", "{'a': 1} should not be valid under {'required': ['a']}")]),
    ({"if": {"type": "string"}, "then": {"minLength": 2}, "else": {"minimum": 2}}, "a",
     [([], "minLength", "'a' is too short")]),
    ({"if": {"type": "string"}, "then": {"minLength": 2}, "else": {"minimum": 2}}, 1,
     [([], "minimum", "1 is less than the minimum of 2")]),
    ({"$defs": {"n": {"properties": {"k": {"$ref": "#/$defs/n"}}, "type": "object"}},
      "$ref": "#/$defs/n"}, {"k": {"k": 1}}, [(["k", "k"], "type", "1 is not of type 'object'")]),
    # Paths sort as text, so item 10 comes before item 2.
    ({"items": {"type": "null"}}, [None, None, 1] + [None] * 7 + [2],
     [([10], "type", "2 is not of type 'null'"), ([2], "type", "1 is not of type 'null'")]),
]


# Kept out of the parity test: jsonschema 4.26 reports this error at the root path, not at 'a'.
FALSE_SCHEMA_CASE = (
    {"allOf": [{"properties": {"a": False}}]}, {"a": 1},
    [(["a"], None, "False schema does not allow 1")])


@pytest.mark.parametrize("schema, doc, expected", [*CASES, FALSE_SCHEMA_CASE])
def test_recorded_results(schema, doc, expected):
    assert found(schema, doc) == expected


def reference(schema, doc):
    jsonschema = pytest.importorskip("jsonschema")
    checker = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    return [(list(e.absolute_path), e.validator, e.message)
            for e in sorted(checker.iter_errors(doc), key=lambda e: [str(p) for p in e.absolute_path])]


@pytest.mark.parametrize("schema, doc, expected", CASES)
def test_recorded_results_match_jsonschema(schema, doc, expected):
    assert reference(schema, doc) == expected


def slots(node):
    pairs = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
    for key, value in pairs:
        yield node, key
        yield from slots(value)


def mutate(doc, rng):
    doc = copy.deepcopy(doc)
    for _ in range(rng.randint(1, 3)):
        holder, key = rng.choice(list(slots(doc)) or [({"x": 0}, "x")])
        if rng.random() < 0.4:
            del holder[key]
        elif rng.random() < 0.3 and isinstance(holder, dict):
            holder["zz_extra"] = 1
        else:
            holder[key] = rng.choice([None, True, 0, -1, 2.5, "", "x", "2001-02-30", [], ["a", "a"], {}])
    return doc


def test_mutated_fixtures_match_jsonschema():
    rng, invalid, compared = random.Random(11), 0, 0
    for path, name in FIXTURES:
        doc = json.loads(path.read_text(encoding="utf-8"))
        for case in [doc] + [mutate(doc, rng) for _ in range(8)]:
            expected = reference(SCHEMAS[name], case)
            assert found(SCHEMAS[name], case) == expected, path.name
            invalid, compared = invalid + bool(expected), compared + 1
    assert compared >= 300 and invalid >= 200


def test_cli_validates_without_jsonschema():
    doc = REPO / "tests" / "fixtures" / "modules" / "module-demo.json"
    code = ("import sys; sys.modules['jsonschema'] = None\n"
            f"sys.path.insert(0, {str(REPO / 'shared')!r})\n"
            f"from ltcore import validate; sys.exit(validate.main([{str(doc)!r}]))")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr

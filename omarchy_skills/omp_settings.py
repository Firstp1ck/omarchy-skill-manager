"""Restricted OMP YAML edits using PyYAML source marks, never serialization.

Only single-line scalar exclusion entries are editable. The surrounding YAML
must have unambiguous string keys and scalar interpretations shared with the
inspected Bun YAML reader. Candidate semantics are checked after every splice.
"""
from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode
from yaml.tokens import (
    AliasToken, AnchorToken, DirectiveToken, DocumentEndToken, DocumentStartToken,
    FlowEntryToken, TagToken,
)

from .native_settings import MAX_ENTRIES, NativeSettingsError, _fail, _string

_TAG = "tag:yaml.org,2002:"
_MAX_NODES = 32768
_MAX_DEPTH = 64


@dataclass
class _Document:
    data: dict
    root: MappingNode | None
    skills: MappingNode | None
    ignored: SequenceNode | None
    ignored_key: ScalarNode | None
    tokens: list

    @property
    def entries(self):
        return self.data.get("skills", {}).get("ignoredSkills", [])


def _scalar(node):
    tag, value = node.tag.removeprefix(_TAG), node.value
    if tag == "str":
        if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
            _fail("unsupported-format", "Escaped YAML surrogate code units are unsupported; use literal Unicode")
        # PyYAML 1.1 and Bun's YAML reader disagree on implicit numerics. Quoted
        # strings and block strings retain their explicit string interpretation.
        if node.style is None and re.match(r"^[+-]?(?:[0-9]|\.[0-9])", value):
            _fail("unsupported-format", "Quote ambiguous YAML numeric/date strings")
    elif tag == "bool":
        if value not in ("true", "True", "TRUE", "false", "False", "FALSE"):
            _fail("unsupported-format", "YAML 1.1 boolean spellings require quotes")
    elif tag == "null":
        if value not in ("", "~", "null", "Null", "NULL"):
            _fail("unsupported-format", "Unknown YAML null interpretation")
    elif tag == "int":
        if not re.fullmatch(r"[+-]?(?:0|[1-9][0-9]*)", value) or abs(int(value)) > 2**53 - 1:
            _fail("unsupported-format", "Only exact decimal YAML integers are supported")
    elif tag == "float":
        if (not re.fullmatch(r"[+-]?(?:0|[1-9][0-9]*)\.[0-9]+(?:[eE][+-][0-9]+)?", value)
                or not math.isfinite(float(value))):
            _fail("unsupported-format", "Unknown YAML floating-point interpretation")
    else:
        _fail("unsupported-format", "Unsupported YAML scalar interpretation")


def _node_map(node, key):
    if node is None:
        return None, None
    return next(((k, v) for k, v in node.value if k.value == key), (None, None))


def _line_end(text, index):
    end = text.find("\n", index)
    return len(text) if end == -1 else end + 1


def _block_span(text, node):
    start = text.rfind("\n", 0, node.start_mark.index) + 1
    end = _line_end(text, node.end_mark.index)
    prefix = text[start:node.start_mark.index]
    if not re.fullmatch(r" *- +", prefix):
        _fail("unsupported-shape", "OMP exclusions need one scalar per block-list line")
    return start, end


def _parse(text):
    # These alternate YAML line separators make physical-line splicing ambiguous.
    if any(c in text for c in ("\ufeff", "\x85", "\u2028", "\u2029")) or re.search(r"\r(?!\n)", text):
        _fail("unsupported-format", "OMP YAML edits support LF or CRLF without BOM")
    try:
        tokens = []
        for token in yaml.scan(text, Loader=yaml.SafeLoader):
            if isinstance(token, (AliasToken, AnchorToken, TagToken, DirectiveToken, DocumentStartToken, DocumentEndToken)):
                _fail("unsupported-format", "YAML anchors, aliases, tags, directives and document markers are unsupported")
            tokens.append(token)
            if len(tokens) > _MAX_NODES * 4:
                _fail("too-large", "OMP YAML token limit exceeded")
        loader = yaml.SafeLoader(text)
        try:
            root = loader.get_single_node()
            stack, count = [(root, 0)] if root else [], 0
            while stack:
                node, depth = stack.pop()
                count += 1
                if count > _MAX_NODES or depth > _MAX_DEPTH:
                    _fail("too-large", "OMP YAML structure exceeds node/depth bounds")
                if isinstance(node, ScalarNode):
                    _scalar(node)
                    continue
                if len(node.value) > MAX_ENTRIES:
                    _fail("unsupported-shape", "OMP YAML containers exceed the entry bound")
                if isinstance(node, MappingNode) and node.tag == _TAG + "map":
                    seen = set()
                    for key, value in node.value:
                        if not isinstance(key, ScalarNode) or key.tag != _TAG + "str":
                            _fail("unsupported-shape", "YAML mappings require unambiguous string keys; merges are unsupported")
                        _scalar(key)
                        if key.value in seen:
                            _fail("ambiguous-entry", "Duplicate YAML mapping keys")
                        seen.add(key.value)
                        stack.append((value, depth + 1))
                elif isinstance(node, SequenceNode) and node.tag == _TAG + "seq":
                    stack.extend((value, depth + 1) for value in node.value)
                else:
                    _fail("unsupported-shape", "Unsupported YAML collection")
            if root is not None and not isinstance(root, MappingNode):
                _fail("unsupported-shape", "OMP settings require a YAML mapping")
            data = loader.construct_document(root) if root is not None else {}
        finally:
            loader.dispose()
    except yaml.YAMLError as exc:
        # Parser diagnostics include source lines, which may contain credentials.
        raise NativeSettingsError("unsupported-format", f"Cannot parse OMP YAML ({type(exc).__name__})") from None
    _, skills = _node_map(root, "skills")
    if skills is not None and not isinstance(skills, MappingNode):
        _fail("unsupported-shape", "OMP skills must be a YAML mapping")
    ignored_key, ignored = _node_map(skills, "ignoredSkills")
    if ignored is not None:
        if not isinstance(ignored, SequenceNode):
            _fail("unsupported-shape", "OMP skills.ignoredSkills must be a list")
        if ignored.flow_style and ignored.start_mark.line != ignored.end_mark.line:
            _fail("unsupported-shape", "Edited flow lists must fit on one line")
        seen = set()
        for item in ignored.value:
            if (not isinstance(item, ScalarNode) or item.tag != _TAG + "str"
                    or item.style not in (None, "'", '"') or item.start_mark.line != item.end_mark.line):
                _fail("unsupported-shape", "OMP exclusions need single-line string scalars")
            _string(item.value, "OMP exclusion pattern")
            if item.value in seen:
                _fail("ambiguous-entry", "Duplicate OMP exclusion patterns")
            seen.add(item.value)
            if not ignored.flow_style:
                _block_span(text, item)
    return _Document(data, root, skills, ignored, ignored_key, tokens)


def local_policy(text):
    doc = _parse(text)
    result = {"entries": copy.deepcopy(doc.entries), "skills": copy.deepcopy(doc.data.get("skills", {}))}
    for key in ("disabledExtensions", "enabledProviders", "extensions", "discovery"):
        if key in doc.data:
            result[key] = copy.deepcopy(doc.data[key])
    return result


def _splice(text, edits):
    for start, end, value in sorted(edits, reverse=True):
        text = text[:start] + value + text[end:]
    return text


def _commas(doc, start, end):
    return [t for t in doc.tokens if isinstance(t, FlowEntryToken) and start <= t.start_mark.index < end]


def _flow_append(text, node, value):
    if node.start_mark.line != node.end_mark.line:
        _fail("unsupported-shape", "Edited flow mappings/lists must fit on one line")
    end = node.end_mark.index - 1
    last = node.value[-1] if node.value else None
    if isinstance(node, MappingNode) and last:
        last = last[1]
    # Insert before any trailing comma so that a pre-existing delimiter stays
    # in place when the appended item is released.
    pos = last.end_mark.index if last is not None else end
    return text[:pos] + (", " if last is not None else "") + value + text[pos:]


def _block_insert(text, node, value):
    # Inserting before the first key also preserves an unterminated block scalar
    # at the end of a config. Appending a newline could change its chomp result.
    key = node.value[0][0]
    start = text.rfind("\n", 0, key.start_mark.index) + 1
    return text[:start] + value + text[start:]


def _append(text, doc, name):
    literal = json.dumps(name, ensure_ascii=False)
    newline = "\r\n" if "\r\n" in text else "\n"
    if doc.ignored is not None:
        node = doc.ignored
        if node.flow_style:
            return _flow_append(text, node, literal)
        last = node.value[-1]
        _, end = _block_span(text, last)
        indent = " " * node.start_mark.column
        prefix = newline if end and text[end - 1] != "\n" else ""
        return text[:end] + prefix + indent + "- " + literal + newline + text[end:]
    if doc.skills is not None:
        node = doc.skills
        if node.flow_style:
            return _flow_append(text, node, '"ignoredSkills": [' + literal + "]")
        indent = " " * node.value[0][0].start_mark.column
        value = indent + "ignoredSkills:" + newline + indent + "  - " + literal + newline
        return _block_insert(text, node, value)
    if doc.root is not None and doc.root.flow_style:
        return _flow_append(text, doc.root, '"skills": {"ignoredSkills": [' + literal + "]}")
    indent = " " * doc.root.value[0][0].start_mark.column if doc.root is not None else ""
    value = indent + "skills:" + newline + indent + "  ignoredSkills:" + newline + indent + "    - " + literal + newline
    if doc.root is not None:
        return _block_insert(text, doc.root, value)
    return text + (newline if text and not text.endswith("\n") else "") + value


def _remove(text, doc, index):
    seq = doc.ignored
    item = seq.value[index]
    if seq.flow_style:
        edits = [(item.start_mark.index, item.end_mark.index, "")]
        # Remove one separator token only; preserve all adjacent whitespace.
        following = _commas(doc, item.end_mark.index, seq.end_mark.index)
        preceding = _commas(doc, seq.start_mark.index, item.start_mark.index)
        comma = (preceding[-1] if index == len(seq.value) - 1 and preceding
                 else following[0] if following else None)
        if comma:
            edits.append((comma.start_mark.index, comma.end_mark.index, ""))
        return _splice(text, edits)
    start, end = _block_span(text, item)
    if text[item.end_mark.index:end].strip():
        _fail("entry-drift", "A comment inside the owned YAML entry prevents safe removal")
    if len(seq.value) > 1:
        return text[:start] + text[end:]
    # Retain an explicit empty list. Leaving a bare mapping key would mean null.
    indent = max(seq.start_mark.column, doc.ignored_key.start_mark.column + 2)
    newline = "\r\n" if text[start:end].endswith("\r\n") else "\n" if text[start:end].endswith("\n") else ""
    return text[:start] + " " * indent + "[]" + newline + text[end:]


def edit(text, selector, enabled, record):
    """Return text/disposition/prior fields for the shared ownership coordinator."""
    doc = _parse(text)
    name = selector.value
    present = name in doc.entries
    index = doc.entries.index(name) if present else None
    current = name if present else None
    if record and (not present or current != record["expected"]):
        _fail("entry-drift", "The targeted OMP exclusion changed")
    if record and record["owned"]:
        # Check deletability on repeated disable as well as on release.
        candidate = _remove(text, doc, index)
    elif enabled or present:
        candidate = text
    else:
        if len(doc.entries) >= MAX_ENTRIES:
            _fail("unsupported-shape", "OMP exclusion entry limit reached")
        candidate = _append(text, doc, name)
    if enabled:
        disposition = None
        result = candidate
    elif record:
        disposition, result = record, text
    elif present:
        disposition, result = False, text
    else:
        disposition, result = True, candidate
    wanted = copy.deepcopy(doc.data)
    if result != text:
        entries = wanted.setdefault("skills", {}).setdefault("ignoredSkills", [])
        if enabled:
            entries.remove(name)
        else:
            entries.append(name)
    if _parse(result).data != wanted:
        _fail("unsupported-format", "OMP source-mark edit changed unrelated settings")
    return result, disposition, present, current

"""Small JSONC reader with span-based edits. Comments outside edited values survive."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from .common import SkillError

TOKEN = re.compile(r'\s+|//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|true\b|false\b|null\b|[{}\[\],:]')


@dataclass
class Node:
    value: Any
    start: int
    end: int
    children: dict | list = field(default_factory=dict)


def parse(text: str) -> Node:
    tokens, pos = [], 0
    for match in TOKEN.finditer(text):
        if match.start() != pos:
            raise SkillError(f"Invalid JSONC at character {pos}")
        pos = match.end()
        token = match.group()
        if not token.isspace() and not token.startswith(("//", "/*")):
            tokens.append((token, match.start(), match.end()))
    if pos != len(text):
        raise SkillError(f"Invalid JSONC at character {pos}")
    index = 0

    def take(expected=None):
        nonlocal index
        if index >= len(tokens):
            raise SkillError("Unexpected end of JSONC")
        item = tokens[index]
        if expected and item[0] != expected:
            raise SkillError(f"Expected {expected} in JSONC")
        index += 1
        return item

    def value(depth=0):
        if depth > 64:
            raise SkillError("JSONC is too deeply nested")
        token, start, end = take()
        if token in ("{", "["):
            obj = token == "{"
            children, result = ({}, {}) if obj else ([], [])
            closing = "}" if obj else "]"
            while index < len(tokens) and tokens[index][0] != closing:
                if obj:
                    key = take()[0]
                    if not key.startswith('"'):
                        raise SkillError("JSONC object keys must be quoted")
                    key = json.loads(key)
                    if key in result:
                        raise SkillError(f"Duplicate JSONC key: {key}")
                    take(":")
                    child = value(depth + 1)
                    children[key], result[key] = child, child.value
                else:
                    child = value(depth + 1)
                    children.append(child)
                    result.append(child.value)
                if index < len(tokens) and tokens[index][0] == ",":
                    take(",")
                elif index >= len(tokens) or tokens[index][0] != closing:
                    raise SkillError("Missing JSONC comma")
            _, _, end = take(closing)
            return Node(result, start, end, children)
        try:
            return Node(json.loads(token), start, end)
        except ValueError as exc:
            raise SkillError("Invalid JSONC value") from exc

    root = value()
    if index != len(tokens):
        raise SkillError("Trailing JSONC data")
    return root


def loads(text: str) -> dict:
    result = parse(text).value
    if not isinstance(result, dict):
        raise SkillError("Configuration must be a JSON object")
    return result


def _insert(text: str, node: Node, rendered: str) -> str:
    children = list(node.children.values()) if isinstance(node.children, dict) else node.children
    if children:
        last = children[-1]
        suffix = text[last.end:node.end - 1]
        stripped = re.sub(r'//[^\n]*|/\*[\s\S]*?\*/', '', suffix).strip()
        if not stripped.startswith(","):
            text = text[:last.end] + "," + text[last.end:]
            end = node.end + 1
        else:
            end = node.end
    else:
        end = node.end
    return text[:end - 1] + "\n" + rendered + "\n" + text[end - 1:]


def set_value(text: str, keys: list[str], value: Any, *, append=False) -> str:
    root = parse(text)
    node = root
    for i, key in enumerate(keys):
        if not isinstance(node.value, dict):
            raise SkillError(f"Expected object at {'.'.join(keys[:i])}")
        if key not in node.children:
            nested = value
            for remaining in reversed(keys[i + 1:]):
                nested = {remaining: nested}
            return _insert(text, node, json.dumps(key) + ": " + json.dumps(nested, ensure_ascii=False))
        node = node.children[key]
    if append:
        if not isinstance(node.value, list):
            raise SkillError("Expected a configuration array")
        result = text
        for item in value:
            if item not in node.value:
                result = _insert(result, node, json.dumps(item, ensure_ascii=False))
                node = parse(result)
                for key in keys:
                    node = node.children[key]
        return result
    # Replacing a structured value could delete embedded comments. Fail closed.
    if isinstance(node.value, (list, dict)) and re.search(r'//|/\*', text[node.start:node.end]):
        raise SkillError("Cannot replace a commented configuration value safely")
    return text[:node.start] + json.dumps(value, ensure_ascii=False) + text[node.end:]

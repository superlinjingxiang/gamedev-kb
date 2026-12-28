"""A small, dependency-free YAML subset loader.

GameDevKB keeps its core free of third-party dependencies, so configuration files
(``kb.yaml``, ``routing-map.yaml``, ``lexicon.yaml``, ``tables.schema.yaml``) and Markdown
front matter are parsed with this loader. It is used even when PyYAML is installed, so parsing
(and therefore ranking) never depends on the environment - YAML 1.1 quirks such as ``on``, ``yes``
or ``no`` turning into booleans do not apply here (only ``true`` and ``false`` are booleans).

Supported subset:

* block mappings and block sequences (including ``- key: value`` sequence items)
* flow collections: ``[a, "b, c"]`` and ``{k: v, other: [1, 2]}``
* single/double quoted scalars, plain scalars, ints, floats, booleans, null
* literal (``|``) and folded (``>``) block scalars
* ``#`` comments
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

__all__ = ["YamlError", "loads", "loads_mini"]

_INT_RE = re.compile(r"^[-+]?\d+$")
_FLOAT_RE = re.compile(r"^[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?$")


class YamlError(ValueError):
    """Raised when the input is outside the supported YAML subset."""


@dataclass
class _Line:
    indent: int
    content: str
    number: int


def loads(text: str) -> Any:
    """Parse YAML text with the built-in subset parser."""
    return loads_mini(text)


def loads_mini(text: str) -> Any:
    """Parse YAML text with the built-in subset parser."""
    return _Parser(text).parse()


def _strip_comment(raw: str) -> str:
    """Remove a trailing ``# comment`` that is not inside quotes."""
    quote = ""
    for idx, ch in enumerate(raw):
        if quote:
            if ch == quote:
                # '' escapes a single quote inside single-quoted scalars
                if quote == "'" and idx + 1 < len(raw) and raw[idx + 1] == "'":
                    continue
                quote = ""
            elif ch == "\\" and quote == '"':
                continue
        elif ch in ("'", '"') and (idx == 0 or raw[idx - 1] in " \t[{,:"):
            quote = ch
        elif ch == "#" and (idx == 0 or raw[idx - 1] in " \t"):
            return raw[:idx].rstrip()
    return raw.rstrip()


def _find_mapping_colon(text: str) -> int:
    """Return the index of the key/value colon of a mapping entry, or -1."""
    quote = ""
    depth = 0
    for idx, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in ("'", '"') and (idx == 0 or depth > 0 or text[:idx].strip() == ""):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == ":" and depth == 0 and (idx + 1 == len(text) or text[idx + 1] in " \t"):
            return idx
    return -1


def _unquote(token: str) -> str:
    if token.startswith('"'):
        body = token[1:-1]
        return (
            body.replace("\\\\", "\x00")
            .replace('\\"', '"')
            .replace("\\n", "\n")
            .replace("\\t", "\t")
            .replace("\x00", "\\")
        )
    return token[1:-1].replace("''", "'")


def _scalar(token: str) -> Any:
    token = token.strip()
    if not token:
        return None
    if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
        return _unquote(token)
    low = token.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if _INT_RE.match(token):
        try:
            return int(token)
        except ValueError:  # pragma: no cover - defensive
            return token
    if _FLOAT_RE.match(token) and any(c in token for c in ".eE"):
        try:
            return float(token)
        except ValueError:  # pragma: no cover - defensive
            return token
    return token


class _FlowParser:
    """Recursive-descent parser for ``[...]`` and ``{...}`` flow collections."""

    def __init__(self, text: str, line: int) -> None:
        self.text = text
        self.pos = 0
        self.line = line

    def error(self, msg: str) -> YamlError:
        return YamlError(f"line {self.line}: {msg} in flow collection {self.text!r}")

    def skip_ws(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in " \t\r\n":
            self.pos += 1

    def parse(self) -> Any:
        value = self.parse_value()
        self.skip_ws()
        if self.pos != len(self.text):
            raise self.error("unexpected trailing characters")
        return value

    def parse_value(self) -> Any:
        self.skip_ws()
        if self.pos >= len(self.text):
            raise self.error("unexpected end")
        ch = self.text[self.pos]
        if ch == "[":
            return self.parse_seq()
        if ch == "{":
            return self.parse_map()
        if ch in ("'", '"'):
            return _unquote(self.read_quoted())
        return _scalar(self.read_plain())

    def read_quoted(self) -> str:
        quote = self.text[self.pos]
        start = self.pos
        self.pos += 1
        while self.pos < len(self.text):
            ch = self.text[self.pos]
            if quote == '"' and ch == "\\":
                self.pos += 2
                continue
            if ch == quote:
                if quote == "'" and self.text[self.pos + 1 : self.pos + 2] == "'":
                    self.pos += 2
                    continue
                self.pos += 1
                return self.text[start : self.pos]
            self.pos += 1
        raise self.error("unterminated quoted scalar")

    def read_plain(self, stop: str = ",]}") -> str:
        start = self.pos
        while self.pos < len(self.text) and self.text[self.pos] not in stop:
            if self.text[self.pos] == ":" and ":" in stop:
                nxt = self.text[self.pos + 1 : self.pos + 2]
                if nxt in ("", " ", "\t"):
                    break
            self.pos += 1
        return self.text[start : self.pos].strip()

    def parse_seq(self) -> list[Any]:
        self.pos += 1
        items: list[Any] = []
        while True:
            self.skip_ws()
            if self.pos >= len(self.text):
                raise self.error("unterminated sequence")
            if self.text[self.pos] == "]":
                self.pos += 1
                return items
            items.append(self.parse_value())
            self.skip_ws()
            if self.pos < len(self.text) and self.text[self.pos] == ",":
                self.pos += 1

    def parse_map(self) -> dict[str, Any]:
        self.pos += 1
        result: dict[str, Any] = {}
        while True:
            self.skip_ws()
            if self.pos >= len(self.text):
                raise self.error("unterminated mapping")
            if self.text[self.pos] == "}":
                self.pos += 1
                return result
            if self.text[self.pos] in ("'", '"'):
                key = _unquote(self.read_quoted())
            else:
                key = self.read_plain(stop=":,}")
            self.skip_ws()
            if self.pos < len(self.text) and self.text[self.pos] == ":":
                self.pos += 1
                result[str(key)] = self.parse_value()
            else:
                result[str(key)] = None
            self.skip_ws()
            if self.pos < len(self.text) and self.text[self.pos] == ",":
                self.pos += 1


class _Parser:
    def __init__(self, text: str) -> None:
        self.raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.i = 0

    # -- line helpers -----------------------------------------------------
    def peek(self) -> _Line | None:
        while self.i < len(self.raw):
            raw = self.raw[self.i]
            if raw.strip() in ("---", "...") and not raw.startswith(" "):
                self.i += 1
                continue
            content = _strip_comment(raw)
            if content.strip():
                if "\t" in raw[: len(raw) - len(raw.lstrip())]:
                    raise YamlError(f"line {self.i + 1}: tabs are not allowed for indentation")
                indent = len(content) - len(content.lstrip(" "))
                return _Line(indent, content.strip(), self.i + 1)
            self.i += 1
        return None

    def advance(self) -> None:
        self.i += 1

    # -- grammar ------------------------------------------------------------
    def parse(self) -> Any:
        first = self.peek()
        if first is None:
            return None
        value = self.parse_block(first.indent)
        rest = self.peek()
        if rest is not None:
            raise YamlError(f"line {rest.number}: unexpected content {rest.content!r}")
        return value

    def parse_block(self, indent: int) -> Any:
        line = self.peek()
        if line is None:
            return None
        if _is_seq_item(line.content):
            return self.parse_seq(indent)
        if _find_mapping_colon(line.content) >= 0:
            return self.parse_map(indent)
        # A lone scalar / flow collection document
        self.advance()
        return self.parse_inline(line.content, line.number)

    def parse_inline(self, text: str, number: int) -> Any:
        text = text.strip()
        if text.startswith(("[", "{")):
            return _FlowParser(text, number).parse()
        return _scalar(text)

    def parse_map(self, indent: int) -> dict[str, Any]:
        result: dict[str, Any] = {}
        while True:
            line = self.peek()
            if line is None or line.indent < indent:
                return result
            if line.indent > indent:
                raise YamlError(f"line {line.number}: unexpected indentation")
            if _is_seq_item(line.content):
                return result
            colon = _find_mapping_colon(line.content)
            if colon < 0:
                raise YamlError(f"line {line.number}: expected 'key: value', got {line.content!r}")
            key_raw = line.content[:colon].strip()
            key = _unquote(key_raw) if key_raw[:1] in ("'", '"') else key_raw
            rest = line.content[colon + 1 :]
            self.advance()
            result[str(key)] = self.parse_value(rest, indent, line.number)

    def parse_value(self, rest: str, indent: int, number: int) -> Any:
        rest = rest.strip()
        if rest[:1] in ("|", ">") and rest.rstrip("+-") in ("|", ">"):
            return self.parse_block_scalar(rest, indent)
        if rest[:1] in ("[", "{"):
            rest = self.join_multiline_flow(rest)
        if rest:
            return self.parse_inline(rest, number)
        nxt = self.peek()
        if nxt is None:
            return None
        if nxt.indent > indent or (nxt.indent == indent and _is_seq_item(nxt.content)):
            return self.parse_block(nxt.indent)
        return None

    def join_multiline_flow(self, rest: str) -> str:
        """Append following raw lines until the brackets of a flow collection balance."""
        parts = [rest]
        while _flow_depth(" ".join(parts)) > 0 and self.i < len(self.raw):
            parts.append(_strip_comment(self.raw[self.i]).strip())
            self.i += 1
        return " ".join(p for p in parts if p)

    def parse_block_scalar(self, header: str, indent: int) -> str:
        style, chomp = header[0], header[1:]
        lines: list[str] = []
        block_indent: int | None = None
        while self.i < len(self.raw):
            raw = self.raw[self.i]
            if raw.strip() == "":
                lines.append("")
                self.i += 1
                continue
            cur = len(raw) - len(raw.lstrip(" "))
            if cur <= indent:
                break
            if block_indent is None:
                block_indent = cur
            if cur < block_indent:
                break
            lines.append(raw[block_indent:])
            self.i += 1
        while lines and lines[-1] == "" and chomp != "+":
            lines.pop()
        if style == "|":
            text = "\n".join(lines)
        else:
            text = " ".join(part if part else "\n" for part in lines).replace(" \n ", "\n")
        if chomp != "-" and text:
            text += "\n"
        return text

    def parse_seq(self, indent: int) -> list[Any]:
        items: list[Any] = []
        while True:
            line = self.peek()
            if line is None or line.indent != indent or not _is_seq_item(line.content):
                if line is not None and line.indent > indent:
                    raise YamlError(f"line {line.number}: unexpected indentation")
                return items
            body = line.content[1:]
            item = body.strip()
            self.advance()
            if not item:
                nxt = self.peek()
                if nxt is not None and nxt.indent > indent:
                    items.append(self.parse_block(nxt.indent))
                else:
                    items.append(None)
                continue
            colon = _find_mapping_colon(item)
            if colon >= 0 and not item.startswith(("[", "{")):
                sub_indent = indent + 1 + (len(body) - len(body.lstrip(" ")))
                key_raw = item[:colon].strip()
                key = _unquote(key_raw) if key_raw[:1] in ("'", '"') else key_raw
                entry: dict[str, Any] = {str(key): self.parse_value(item[colon + 1 :], sub_indent, line.number)}
                nxt = self.peek()
                if nxt is not None and nxt.indent == sub_indent and not _is_seq_item(nxt.content):
                    entry.update(self.parse_map(sub_indent))
                items.append(entry)
            elif _is_seq_item(item):
                # nested inline sequence item: "- - a"
                sub_indent = indent + 1 + (len(body) - len(body.lstrip(" ")))
                self.raw.insert(self.i, " " * sub_indent + item)
                items.append(self.parse_seq(sub_indent))
            else:
                items.append(self.parse_inline(item, line.number))


def _flow_depth(text: str) -> int:
    depth = 0
    quote = ""
    for ch in text:
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("'", '"'):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
    return depth


def _is_seq_item(content: str) -> bool:
    return content == "-" or content.startswith("- ")

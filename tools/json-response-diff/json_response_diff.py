#!/usr/bin/env python3
"""Strict, offline, left-to-right comparison of two local UTF-8 JSON files."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
from itertools import chain
import os
import re
import stat
import sys

VERSION = "1.0.0"
MAX_BYTES = 4 * 1024 * 1024
MAX_DEPTH = 64
MAX_TOKENS = 100_000
MAX_DIFFERENCES = 10_000
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_NUMBER_CHARS = 128
MAX_EXPONENT = 10_000
MAX_EXCLUSIONS = 100
MAX_POINTER_BYTES = 1024
MISSING = object()


class DiffError(Exception):
    """An expected input, usage, output, or resource failure."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Number:
    kind: str
    token: str
    value: Decimal


def quoted(value: str) -> str:
    # Escapes terminal control characters, including those in paths and keys.
    return json.dumps(value, ensure_ascii=True)


def parse_number(token: str) -> Number:
    if len(token) > MAX_NUMBER_CHARS:
        raise DiffError("number_limit", f"Number token exceeds {MAX_NUMBER_CHARS} characters.")
    parts = re.split("[eE]", token)
    if len(parts) == 2 and abs(int(parts[1])) > MAX_EXPONENT:
        raise DiffError("number_limit", f"Number exponent exceeds +/-{MAX_EXPONENT}.")
    try:
        value = Decimal(token)
    except InvalidOperation as exc:
        raise DiffError("invalid_number", "Invalid JSON number.") from exc
    kind = "decimal" if any(char in token for char in ".eE") else "integer"
    return Number(kind, token, value)


def reject_constant(token: str):
    raise DiffError("non_finite", f"Non-finite JSON constant {quoted(token)} is forbidden.")


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            preview = key if len(key) <= 80 else key[:80] + "..."
            raise DiffError("duplicate_key", f"Duplicate object key {quoted(preview)}.")
        result[key] = value
    return result


def preflight(text: str) -> None:
    """Bound nesting and lexical tokens before allocating the parsed tree.

    This is a resource scanner, not a JSON validator. json.loads validates grammar.
    Keys and values both count; punctuation and whitespace do not.
    """
    depth = tokens = index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if char.isspace() or char in ",:":
            index += 1
            continue
        if char in "}]":
            depth -= 1
            index += 1
            continue
        tokens += 1
        if tokens > MAX_TOKENS:
            raise DiffError("token_limit", f"Input exceeds {MAX_TOKENS} lexical tokens (keys included).")
        if char in "{[":
            depth += 1
            if depth > MAX_DEPTH:
                raise DiffError("depth_limit", f"Container nesting exceeds {MAX_DEPTH} levels.")
            index += 1
        elif char == '"':
            index += 1
            while index < size:
                if text[index] == "\\":
                    index += 2
                elif text[index] == '"':
                    index += 1
                    break
                else:
                    index += 1
        else:
            index += 1
            while index < size and text[index] not in '{}[],:" \t\r\n':
                index += 1


def validate_strings(root: object) -> None:
    pending = [root]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif isinstance(value, str) and any(0xD800 <= ord(char) <= 0xDFFF for char in value):
            raise DiffError("invalid_unicode", "Unpaired Unicode surrogate in a string or object key.")


def load_document(path: str, side: str) -> object:
    label = f"{side} input {quoted(path)}"
    try:
        # Refuse FIFOs/devices/directories; O_NONBLOCK closes the stat/open FIFO race on POSIX.
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode):
            raise DiffError("not_regular_file", f"{label}: expected a regular local file.")
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise DiffError("not_regular_file", f"{label}: expected a regular local file.")
            if info.st_size > MAX_BYTES:
                raise DiffError("size_limit", f"{label}: exceeds {MAX_BYTES} bytes.")
            raw = stream.read(MAX_BYTES + 1)
    except OSError as exc:
        raise DiffError("input_io", f"Cannot read {label}: {exc.strerror or type(exc).__name__}.") from exc
    if len(raw) > MAX_BYTES:
        raise DiffError("size_limit", f"{label}: exceeds {MAX_BYTES} bytes.")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise DiffError("invalid_utf8", f"{label}: invalid UTF-8 at byte {exc.start}.") from exc
    try:
        preflight(text)
        value = json.loads(text, object_pairs_hook=unique_object,
                           parse_int=parse_number, parse_float=parse_number,
                           parse_constant=reject_constant)
        validate_strings(value)
        return value
    except json.JSONDecodeError as exc:
        raise DiffError("invalid_json", f"{label}: invalid JSON at line {exc.lineno}, column {exc.colno} ({exc.msg}).") from exc
    except DiffError as exc:
        raise DiffError(exc.code, f"{label}: {exc}") from exc


def validate_exclusions(paths: list[str]) -> frozenset[str]:
    if len(paths) > MAX_EXCLUSIONS:
        raise DiffError("usage", f"At most {MAX_EXCLUSIONS} --exclude options are allowed.")
    for path in paths:
        if len(path.encode("utf-8")) > MAX_POINTER_BYTES:
            raise DiffError("usage", f"Exclude pointer exceeds {MAX_POINTER_BYTES} UTF-8 bytes.")
        if path and not path.startswith("/"):
            raise DiffError("usage", "--exclude requires a JSON Pointer beginning with '/', or '' for the root.")
        if re.search(r"~(?:[^01]|$)", path):
            raise DiffError("usage", f"Invalid JSON Pointer escape in {quoted(path)}; use ~0 and ~1.")
    return frozenset(paths)


def pointer(parts: tuple[str, ...]) -> str:
    return "/" + "/".join(parts) if parts else ""


def segment(key: str | int) -> str:
    return str(key).replace("~", "~0").replace("/", "~1")


def value_type(value: object) -> str:
    if isinstance(value, Number):
        return value.kind
    return {dict: "object", list: "array", str: "string", bool: "boolean", type(None): "null"}[type(value)]


def snapshot(value: object) -> dict:
    """Typed exact scalar values; compound summaries keep reports bounded.

    A missing or type-changed subtree is one difference at its own pointer.
    The report is a structural diff, not a patch or an input reconstruction.
    """
    kind = value_type(value)
    if kind in ("object", "array"):
        return {"type": kind, "size": len(value)}
    return {"type": kind, "value": value.token if isinstance(value, Number) else value}


def walk_differences(parts: tuple[str, ...], before: object, after: object,
                     excluded: frozenset[tuple[str, ...]]):
    # Shared path segments avoid copying long prefixes across siblings or levels.
    # Recursion is safe here: input container depth was capped at 64 before parsing.
    if parts in excluded:
        return
    if before is MISSING:
        yield {"kind": "added", "path": pointer(parts), "after": snapshot(after)}
    elif after is MISSING:
        yield {"kind": "removed", "path": pointer(parts), "before": snapshot(before)}
    elif value_type(before) != value_type(after):
        yield {"kind": "changed", "path": pointer(parts), "before": snapshot(before), "after": snapshot(after)}
    elif isinstance(before, dict):
        for key in sorted(before.keys() | after.keys()):
            yield from walk_differences(parts + (segment(key),), before.get(key, MISSING),
                                        after.get(key, MISSING), excluded)
    elif isinstance(before, list):
        for index in range(max(len(before), len(after))):
            yield from walk_differences(parts + (str(index),),
                                        before[index] if index < len(before) else MISSING,
                                        after[index] if index < len(after) else MISSING, excluded)
    else:
        same = before.value == after.value if isinstance(before, Number) else before == after
        if not same:
            yield {"kind": "changed", "path": pointer(parts), "before": snapshot(before), "after": snapshot(after)}


def difference_lines(item: dict):
    yield item["kind"].upper() + " " + quoted(item["path"]) + "\n"
    if "before" in item:
        yield "  left:  " + describe(item["before"]) + "\n"
    if "after" in item:
        yield "  right: " + describe(item["after"]) + "\n"


def compare(left: object, right: object, excluded: frozenset[str], output_format: str) -> list[dict]:
    differences = []
    minimum_bytes = 0
    excluded_parts = frozenset(tuple(path.split("/")[1:]) if path else () for path in excluded)
    for item in walk_differences((), left, right, excluded_parts):
        if len(differences) >= MAX_DIFFERENCES:
            raise DiffError("difference_limit", f"More than {MAX_DIFFERENCES} differences; comparison is incomplete. No partial result returned.")
        if output_format == "json":
            # A lower bound for the final pretty report, checked BEFORE retaining records.
            # This also bounds memory when many leaves share a very long pointer prefix.
            chunks = json.JSONEncoder(ensure_ascii=True, separators=(",", ":")).iterencode(item)
        else:
            chunks = difference_lines(item)
        minimum_bytes += sum(len(chunk.encode("utf-8")) for chunk in chunks)
        if minimum_bytes > MAX_OUTPUT_BYTES:
            raise DiffError("output_limit", f"Report exceeds {MAX_OUTPUT_BYTES} UTF-8 bytes; comparison is incomplete. No partial result returned.")
        differences.append(item)
    return differences


def describe(value: dict) -> str:
    kind = value["type"]
    if kind in ("object", "array"):
        return f"{kind}(size={value['size']})"
    data = value["value"]
    text = data if kind in ("integer", "decimal") else json.dumps(data, ensure_ascii=True)
    return f"{kind} {text}"


def bounded_output(chunks) -> str:
    total = 0
    parts = []
    for chunk in chunks:
        total += len(chunk.encode("utf-8"))
        if total > MAX_OUTPUT_BYTES:
            raise DiffError("output_limit", f"Report exceeds {MAX_OUTPUT_BYTES} UTF-8 bytes; comparison is incomplete. No partial result returned.")
        parts.append(chunk)
    return "".join(parts)


def render(report: dict, output_format: str) -> str:
    if output_format == "json":
        encoder = json.JSONEncoder(ensure_ascii=True, sort_keys=True, indent=2, allow_nan=False)
        return bounded_output(chain(encoder.iterencode(report), ("\n",)))
    if report["status"] == "error":
        return f"ERROR [{report['error']['code']}]: {report['error']['message']}\nComparison incomplete (exit 2).\n"

    def lines():
        yield "Direction: left -> right\n"
        yield "Excluded pointers: " + json.dumps(report["excluded"], ensure_ascii=True) + "\n"
        if report["status"] == "equal":
            yield "EQUAL: no differences (exit 0).\n"
        else:
            yield f"DIFFERENT: {len(report['differences'])} difference(s) (exit 1).\n"
        for item in report["differences"]:
            yield from difference_lines(item)
    return bounded_output(lines())


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise DiffError("usage", message + ". Run with --help for usage.")


def make_parser() -> argparse.ArgumentParser:
    parser = Parser(description=__doc__, allow_abbrev=False,
                    epilog="Exit codes: 0 equal, 1 different, 2 error/incomplete. Root pointer is ''. Arrays are ordered; 1 differs from 1.0; false differs from 0. Limits: 4 MiB/file, 64 container levels, 100,000 tokens/file, 10,000 differences, 8 MiB report. No network or input writes.")
    parser.add_argument("left", help="baseline JSON file (UTF-8, regular file)")
    parser.add_argument("right", help="candidate JSON file; added/removed are relative to left")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="terminal output format (default: text)")
    parser.add_argument("--exclude", action="append", default=[], metavar="POINTER",
                        help="skip exactly this JSON Pointer and its value; repeatable, no wildcard/name matching")
    parser.add_argument("--version", action="version", version=f"JSON Response Diff {VERSION}")
    return parser


def format_hint(argv: list[str]) -> str:
    """Keep usage failures machine readable when JSON was explicitly requested."""
    result = "text"
    for index, arg in enumerate(argv):
        if arg == "--":
            break
        if arg.startswith("--format="):
            result = arg.partition("=")[2]
        elif arg == "--format" and index + 1 < len(argv):
            result = argv[index + 1]
    return "json" if result == "json" else "text"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    output_format = format_hint(argv)
    try:
        args = make_parser().parse_args(argv)
        output_format = args.format
        excluded = validate_exclusions(args.exclude)
        # Always validate BOTH documents before any exclusion, including the root.
        left = load_document(args.left, "Left")
        right = load_document(args.right, "Right")
        differences = compare(left, right, excluded, output_format)
        report = {"schema_version": 1, "direction": "left_to_right", "complete": True,
                  "status": "different" if differences else "equal", "excluded": sorted(excluded),
                  "summary": {kind: sum(d["kind"] == kind for d in differences)
                              for kind in ("added", "removed", "changed")}, "differences": differences}
        output = render(report, output_format)
        code = 1 if differences else 0
    except (DiffError, MemoryError, RecursionError, UnicodeError, ValueError) as exc:
        if not isinstance(exc, DiffError):
            exc = DiffError("resource_or_encoding", "Resource or encoding failure; comparison is incomplete.")
        report = {"schema_version": 1, "direction": "left_to_right", "status": "error", "complete": False,
                  "error": {"code": exc.code, "message": str(exc)}}
        output = render(report, output_format)
        code = 2
    try:
        target = sys.stdout if output_format == "json" or code != 2 else sys.stderr
        target.write(output)
        target.flush()
    except (OSError, UnicodeError):
        # The consumer may already have received bytes; never claim a complete delivery.
        try:
            sink = os.open(os.devnull, os.O_WRONLY)
            os.dup2(sink, target.fileno())
            os.close(sink)
        except (OSError, ValueError):
            pass
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())

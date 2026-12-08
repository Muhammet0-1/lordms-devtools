#!/usr/bin/env python3
"""AssetCase 1.0.0: bounded, read-only local static asset path precheck.

No network, shell, mutation, asset content reads, symlink following or URL fetching.
POSIX directory descriptors anchor every read; unsupported platforms fail closed.
"""
import argparse
import encodings.utf_8_sig  # preload: read_html decodes utf-8-sig; lazy codec import would open a .pyc mid-scan
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
import json
import os
import re
import stat
import sys
import unicodedata
from urllib.parse import unquote

VERSION = "1.0.0"
LIMITATIONS = ["CSS files and their url()/@import are not parsed",
               "srcset, dynamic JavaScript, framework routing and server rewrites are not evaluated",
               "HTMLParser is not a browser or HTML conformance validator",
               "Asset contents, MIME types, rendering, network and site security are not checked",
               "Use a stable, trusted local snapshot; this is not a hostile concurrent-filesystem sandbox"]
FINDINGS = {"missing", "case_mismatch", "ambiguous", "not_file"}
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
BAD_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
ENCODED_SEPARATOR = re.compile(r"%(?:2f|5c|3f|23)", re.I)


@dataclass(frozen=True)
class Limits:
    max_html: int = 1000
    max_html_bytes: int = 2 * 1024 * 1024
    max_references: int = 20000
    max_entries: int = 50000
    max_depth: int = 64
    max_path_chars: int = 1024
    max_name_bytes: int = 255
    max_total_html_bytes: int = 32 * 1024 * 1024
    max_issues: int = 20000


class Incomplete(Exception):
    pass


class StopParsing(Exception):
    pass


def safe_name(name, limits):
    return (len(name.encode("utf-8", "surrogatepass")) <= limits.max_name_bytes
            and not any(unicodedata.category(c).startswith("C") for c in name)
            and "\\" not in name)


def shown(parts):
    """Only validated root-relative paths reach the report. Never input root."""
    return "$ROOT/" + "/".join(parts)


def open_directory(parts, anchor=None):
    """Open each component relative to a held fd, rejecting symlinks."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open("/", flags) if anchor is None else os.dup(anchor)
    try:
        for part in parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


class Collector(HTMLParser):
    """Collect only supported attributes; expose known unsupported constructs."""
    def __init__(self, budget):
        super().__init__(convert_charrefs=True)
        self.budget = budget
        self.refs = []
        self.issues = []
        self.has_base = False
        self.in_style = False

    def ref(self, kind, value, forced=None):
        if len(self.refs) + len(self.issues) >= self.budget:
            raise StopParsing()
        self.refs.append((self.getpos()[0], kind, value, forced))

    def issue(self, code):
        if len(self.refs) + len(self.issues) >= self.budget:
            raise StopParsing()
        self.issues.append((self.getpos()[0], code))

    def handle_starttag(self, tag, attrs):
        invalid_charref = False
        # HTMLParser can replace/drop invalid numeric entities before callbacks.
        # Fail visibly instead of silently checking the transformed path.
        for match in re.finditer(r"&#(?:x([0-9a-f]+)|([0-9]+));?", self.get_starttag_text(), re.I):
            digits = match.group(1) or match.group(2)
            if len(digits) > 8:
                invalid_charref = True
                break
            number = int(digits, 16 if match.group(1) else 10)
            if number > 0x10FFFF or unicodedata.category(chr(number)).startswith("C"):
                invalid_charref = True
                break
        values = {}
        duplicates = False
        for key, value in attrs:
            if key in values:
                duplicates = True
            values[key] = value
        if tag == "base":
            self.has_base = True
            self.issue("base_element")
        if tag in ("template", "svg", "math"):
            self.issue("unsupported_markup_context")
        if duplicates:
            self.issue("duplicate_attributes")
        if invalid_charref:
            self.issue("invalid_character_reference")
        key = "src" if tag in ("img", "script") else None
        if tag == "link" and "stylesheet" in (values.get("rel") or "").lower().split():
            key = "href"
        if key and key in values:
            forced = "invalid_character_reference" if invalid_charref else ("duplicate_attributes" if duplicates else None)
            self.ref(tag + "." + key, values[key], forced)
        elif tag == "img" and "srcset" not in values:
            self.ref("img.src", None, "missing_attribute")
        elif key == "href":
            self.ref("link.href", None, "missing_attribute")
        if "srcset" in values and tag in ("img", "source"):
            self.ref(tag + ".srcset", None, "srcset")
        if re.search(r"url\s*\(|@import", values.get("style") or "", re.I):
            self.ref("inline_css", None, "inline_css")
        if tag == "style":
            self.in_style = True

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self.in_style and re.search(r"url\s*\(|@import", data, re.I):
            self.ref("inline_css", None, "inline_css")


class Scan:
    def __init__(self, limits):
        self.limits = limits
        self.counts = Counter(html_discovered=0, html_read=0, entries=0,
                              references_total=0, checked=0, excluded=0)
        self.results = []
        self.issues = []
        self.exclusions = Counter()
        self.entries = {}
        self.children = {}
        self.html = []
        self.root_fd = None
        self.total_html_bytes = 0

    def issue(self, code, parts=(), line=None):
        if len(self.issues) >= self.limits.max_issues:
            if self.issues[-1]["code"] != "issue_limit":
                self.issues.append({"code": "issue_limit", "source": "$ROOT/"})
            return
        item = {"code": code, "source": shown(parts)}
        if line is not None:
            item["line"] = line
        self.issues.append(item)

    def inventory(self, parts=()):
        fd = open_directory(parts, self.root_fd)
        try:
            # Bound enumeration BEFORE sorting; do not allocate a huge directory list.
            names = []
            with os.scandir(fd) as iterator:
                for entry in iterator:
                    self.counts["entries"] += 1
                    if self.counts["entries"] > self.limits.max_entries:
                        raise Incomplete("entry_limit")
                    names.append(entry.name)
            names.sort()
            self.children[parts] = []
            subdirs = []
            for name in names:
                if not safe_name(name, self.limits):
                    self.issue("unsupported_entry_name", parts)
                    continue
                path = parts + (name,)
                if len("/".join(path)) > self.limits.max_path_chars:
                    self.issue("path_limit", parts)
                    continue
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except OSError:
                    self.issue("entry_unreadable_or_changed", path)
                    continue
                self.children[parts].append(name)
                if stat.S_ISLNK(info.st_mode):
                    kind = "symlink"
                    self.issue("symlink_skipped", path)
                elif stat.S_ISDIR(info.st_mode):
                    kind = "directory"
                    if len(path) > self.limits.max_depth:
                        self.issue("depth_limit", path)
                    elif info.st_mode & 0o555 == 0:
                        self.issue("directory_unreadable", path)
                    else:
                        subdirs.append(path)
                elif stat.S_ISREG(info.st_mode):
                    kind = "file"
                    if name.lower().endswith((".html", ".htm")):
                        self.counts["html_discovered"] += 1
                        if self.counts["html_discovered"] > self.limits.max_html:
                            raise Incomplete("html_count_limit")
                        self.html.append((path, info))
                else:
                    kind = "special"
                    self.issue("special_entry_skipped", path)
                self.entries[path] = kind
        finally:
            os.close(fd)
        for child in subdirs:
            try:
                self.inventory(child)
            except OSError:
                self.issue("directory_unreadable_or_changed", child)

    def read_html(self, path, expected):
        if expected.st_mode & 0o444 == 0:
            raise Incomplete("html_unreadable")
        if expected.st_size > self.limits.max_html_bytes:
            raise Incomplete("html_size_limit")
        if self.total_html_bytes + expected.st_size > self.limits.max_total_html_bytes:
            raise Incomplete("total_html_size_limit")
        parent = open_directory(path[:-1], self.root_fd)
        fd = None
        try:
            fd = os.open(path[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                         dir_fd=parent)
            current = os.fstat(fd)
            if (not stat.S_ISREG(current.st_mode)
                    or (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
                    != (expected.st_dev, expected.st_ino, expected.st_size, expected.st_mtime_ns)):
                raise Incomplete("html_changed")
            chunks = []
            size = 0
            while True:
                chunk = os.read(fd, min(65536, self.limits.max_html_bytes + 1 - size))
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
                self.total_html_bytes += len(chunk)
                if size > self.limits.max_html_bytes:
                    raise Incomplete("html_size_limit")
                if self.total_html_bytes > self.limits.max_total_html_bytes:
                    raise Incomplete("total_html_size_limit")
            after = os.fstat(fd)
            if (after.st_size, after.st_mtime_ns) != (current.st_size, current.st_mtime_ns):
                raise Incomplete("html_changed")
            try:
                return b"".join(chunks).decode("utf-8-sig", errors="strict")
            except UnicodeDecodeError:
                raise Incomplete("html_invalid_utf8") from None
        finally:
            if fd is not None:
                os.close(fd)
            os.close(parent)

    def resolve_url(self, value, source):
        if value is None or value == "":
            return None, "empty_reference", False
        if any(unicodedata.category(c).startswith("C") for c in value):
            return None, "control_character", False
        if value != value.strip() or "\\" in value:
            return None, "unsupported_path", False
        if re.match(r"^[A-Za-z]:", value):
            return None, "unsupported_path", False
        if value.startswith("//"):
            return None, "protocol_relative", True
        if SCHEME.match(value):
            return None, "data" if value.lower().startswith("data:") else "remote_or_scheme", True
        if value.startswith("#"):
            return None, "fragment_only", True
        # Neither query nor fragment values are ever put in reports.
        path = value.split("#", 1)[0].split("?", 1)[0]
        if not path:
            return None, "query_only", False
        if BAD_PERCENT.search(path):
            return None, "malformed_percent", False
        if ENCODED_SEPARATOR.search(path):
            return None, "encoded_separator_or_delimiter", False
        try:
            path = unquote(path, encoding="utf-8", errors="strict")
        except UnicodeDecodeError:
            return None, "invalid_percent_utf8", False
        if not all(safe_name(p, self.limits) for p in path.split("/")):
            return None, "unsupported_path", False
        if ":" in path or path.startswith("//"):
            return None, "unsupported_path", False
        directory_hint = path.endswith("/") or path.rsplit("/", 1)[-1] in (".", "..")
        parts = [] if path.startswith("/") else list(source[:-1])
        for part in path.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if not parts:
                    return None, "root_escape", False
                parts.pop()
            else:
                parts.append(part)
        # Dot removal must retain the URL's final directory meaning. The empty
        # final component is an internal marker, not a guessed filesystem name.
        requested = tuple(parts) + (("",) if directory_hint else ())
        if len("/".join(requested)) > self.limits.max_path_chars:
            return None, "path_limit", False
        return requested, None, False

    def lookup(self, requested):
        directory_hint = bool(requested and requested[-1] == "")
        if directory_hint:
            requested = requested[:-1]
        actual = ()
        changed = False
        for i, component in enumerate(requested):
            names = self.children.get(actual, [])
            if component in names:
                picked = component
            else:
                candidates = [n for n in names if n.casefold() == component.casefold()]
                normalized = [n for n in names
                              if unicodedata.normalize("NFC", n).casefold()
                              == unicodedata.normalize("NFC", component).casefold()]
                if not candidates and normalized:
                    return {"status": "unicode_candidate", "candidates":
                            [shown(actual + (n,)) for n in normalized[:8]],
                            "candidate_count": len(normalized)}
                if not candidates:
                    return {"status": "missing"}
                if len(candidates) > 1:
                    return {"status": "ambiguous", "candidates":
                            [shown(actual + (n,)) for n in candidates[:8]],
                            "candidate_count": len(candidates)}
                picked = candidates[0]
                changed = True
            actual += (picked,)
            kind = self.entries.get(actual)
            if kind in ("symlink", "special"):
                return {"status": "unsupported_entry"}
            if i < len(requested) - 1 and kind != "directory":
                return {"status": "missing"}
        if directory_hint or self.entries.get(actual) != "file":
            return {"status": "not_file"}
        # Revalidate path through held descriptors; never open final asset content.
        parent = open_directory(actual[:-1], self.root_fd)
        try:
            info = os.stat(actual[-1], dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                return {"status": "unsupported_entry"}
        finally:
            os.close(parent)
        return {"status": "case_mismatch", "candidate": shown(actual)} if changed else {"status": "exact"}

    def process_html(self, path, info):
        try:
            data = self.read_html(path, info)
        except (OSError, Incomplete) as error:
            self.issue(str(error) if isinstance(error, Incomplete) else "html_unreadable_or_changed", path)
            return
        self.counts["html_read"] += 1
        parser = Collector(self.limits.max_references - self.counts["references_total"])
        try:
            parser.feed(data)
            if parser.rawdata.strip():
                self.issue("incomplete_markup", path)
            parser.close()
        except StopParsing:
            self.issue("reference_limit", path)
        except (ValueError, AssertionError, RecursionError):
            self.issue("html_parse_error", path)
        for line, code in parser.issues:
            self.issue(code, path, line)
        for line, kind, value, forced in parser.refs:
            self.counts["references_total"] += 1
            record = {"source": shown(path), "line": line, "kind": kind}
            requested, reason, harmless = (None, forced, False) if forced else self.resolve_url(value, path)
            if requested is not None and parser.has_base:
                reason = "base_element"
                requested = None
            if reason:
                record.update(status="excluded", reason=reason)
                self.counts["excluded"] += 1
                self.exclusions[reason] += 1
                if not harmless:
                    self.issue(reason, path, line)
            else:
                try:
                    result = self.lookup(requested)
                except OSError:
                    result = {"status": "filesystem_changed_or_unreadable"}
                record.update(path=shown(requested), **result)
                if result["status"] in ("unicode_candidate", "unsupported_entry", "filesystem_changed_or_unreadable"):
                    record.update(status="excluded", reason=result["status"])
                    self.counts["excluded"] += 1
                    self.exclusions[result["status"]] += 1
                    self.issue(result["status"], path, line)
                else:
                    self.counts["checked"] += 1
            self.results.append(record)

    def run(self, root):
        try:
            required = ("O_DIRECTORY", "O_NOFOLLOW", "O_CLOEXEC", "O_NONBLOCK")
            if (os.name != "posix" or any(not hasattr(os, x) for x in required)
                    or os.open not in os.supports_dir_fd or os.stat not in os.supports_dir_fd
                    or os.scandir not in os.supports_fd):
                raise Incomplete("platform_unsupported")
            root = os.fspath(root)
            if not root or any(unicodedata.category(c).startswith("C") for c in root):
                raise Incomplete("invalid_root")
            # Keep . and .. until every preceding component has actually been
            # opened. abspath/normpath could erase missing/file/symlink segments.
            if not os.path.isabs(root):
                root = os.path.join(os.getcwd(), root)
            self.root_fd = open_directory(tuple(p for p in root.split("/") if p))
            try:
                self.inventory()
            except Incomplete as error:
                self.issue(str(error))
            if not self.html:
                self.issue("no_html")
            for path, info in sorted(self.html):
                self.process_html(path, info)
        except Incomplete as error:
            self.issue(str(error))
        except (OSError, ValueError):
            self.issue("root_unreadable_or_unsupported")
        finally:
            if self.root_fd is not None:
                os.close(self.root_fd)
        finding_counts = Counter(r["status"] for r in self.results if r["status"] in FINDINGS)
        exit_code = 2 if self.issues else (1 if finding_counts else 0)
        return {"tool": "AssetCase", "version": VERSION, "schema_version": 1,
                "status": {0: "supported_checks_no_findings", 1: "path_findings", 2: "incomplete"}[exit_code],
                "exit_code": exit_code, "counts": dict(self.counts),
                "findings": dict(sorted(finding_counts.items())),
                "exclusions": dict(sorted(self.exclusions.items())),
                "results": self.results, "issues": self.issues, "limitations": LIMITATIONS}


def render_text(report):
    lines = ["AssetCase " + VERSION + " | " + report["status"],
             "checked={checked} excluded={excluded} references={references_total} html_read={html_read}".format(**report["counts"])]
    for result in report["results"]:
        # JSON quoting escapes terminal controls, bidi and non-ASCII output.
        lines.append(json.dumps(result, ensure_ascii=True, sort_keys=True))
    for issue in report["issues"]:
        lines.append("INCOMPLETE " + json.dumps(issue, ensure_ascii=True, sort_keys=True))
    lines.extend("LIMIT: " + item for item in report["limitations"])
    lines.append("exit=" + str(report["exit_code"]) + "; local supported path checks only; browser retest required")
    return "\n".join(lines) + "\n"


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes untrusted argv in errors, including controls.
        self.print_usage(sys.stderr)
        self.exit(2, "assetcase: invalid arguments (see --help)\n")


def main(argv=None):
    cli = SafeArgumentParser(prog="assetcase", description="Read-only local static asset path precheck (Linux/POSIX).")
    cli.add_argument("root", help="static output root; root-relative URLs resolve here")
    cli.add_argument("--format", choices=("text", "json"), default="text")
    args = cli.parse_args(argv)
    report = Scan(Limits()).run(args.root)
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2))
    else:
        print(render_text(report), end="")
    return report["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

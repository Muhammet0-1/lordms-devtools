"""Synthetic acceptance tests; no live sites, accounts or customer data."""
import dataclasses
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOL = Path(__file__).resolve().parents[1] / "assetcase.py"
spec = importlib.util.spec_from_file_location("assetcase", TOOL)
ac = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ac
spec.loader.exec_module(ac)


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="assetcase-test-")
        self.root = Path(self.tmp.name) / "site"
        self.root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, data=b""):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return p

    def scan(self, html=None, **limits):
        if html is not None:
            self.put("index.html", html)
        return ac.Scan(dataclasses.replace(ac.Limits(), **limits)).run(str(self.root))

    def statuses(self, report):
        return [r["status"] for r in report["results"]]

    def codes(self, report):
        return {r["code"] for r in report["issues"]}

    def test_exact_img_script_stylesheet(self):
        for n in ["Logo.png", "app.js", "style.css"]:
            self.put(n, b"ASSET BODY MUST NOT BE READ")
        r = self.scan('<img src="Logo.png"><script src="app.js"></script><link rel="alternate stylesheet" href="style.css">')
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(self.statuses(r), ["exact"] * 3)
        self.assertEqual(r["counts"]["checked"], 3)

    def test_missing_img_and_stylesheet(self):
        r = self.scan('<img src="lost.png"><link rel="stylesheet" href="lost.css">')
        self.assertEqual(r["exit_code"], 1)
        self.assertEqual(r["findings"], {"missing": 2})

    def test_case_filename(self):
        self.put("Logo.png")
        r = self.scan('<img src="logo.png">')
        self.assertEqual(r["exit_code"], 1)
        self.assertEqual(r["results"][0]["candidate"], "$ROOT/Logo.png")

    def test_case_parent_and_filename(self):
        self.put("Assets/Logo.PNG")
        r = self.scan('<img src="assets/logo.png">')
        self.assertEqual(r["results"][0]["candidate"], "$ROOT/Assets/Logo.PNG")
        self.assertEqual(self.statuses(r), ["case_mismatch"])

    def test_exact_wins_over_case_candidates(self):
        self.put("logo.png"); self.put("Logo.png")
        self.assertEqual(self.statuses(self.scan('<img src="logo.png">')), ["exact"])

    def test_ambiguous_filename(self):
        self.put("Logo.png"); self.put("logo.PNG")
        r = self.scan('<img src="LOGO.PNG">')
        self.assertEqual(self.statuses(r), ["ambiguous"])
        self.assertEqual(r["results"][0]["candidate_count"], 2)
        self.assertEqual(r["exit_code"], 1)

    def test_ambiguous_parent(self):
        self.put("Assets/a.png"); self.put("assets/a.png")
        self.assertEqual(self.statuses(self.scan('<img src="ASSETS/a.png">')), ["ambiguous"])

    def test_nested_relative_root_and_dot_segments(self):
        self.put("assets/a.png")
        self.put("pages/deep/page.html", '<img src="../../assets/./a.png"><img src="/assets/a.png">')
        self.assertEqual(self.statuses(self.scan()), ["exact", "exact"])

    def test_spaces_percent_and_literal_plus(self):
        for n in ["a b.png", "a+b.png", "a%b.png"]: self.put(n)
        r = self.scan('<img src="a b.png"><img src="a%20b.png"><img src="a+b.png"><img src="a%25b.png">')
        self.assertEqual(self.statuses(r), ["exact"] * 4)

    def test_query_fragment_removed_and_redacted(self):
        self.put("Logo.png")
        r = self.scan('<img src="Logo.png?token=DO_NOT_LEAK&amp;q=secret#private">')
        self.assertEqual(r["exit_code"], 0)
        text = json.dumps(r) + ac.render_text(r)
        for word in ["DO_NOT_LEAK", "secret", "private", "token", str(self.root)]: self.assertNotIn(word, text)

    def test_unicode_exact(self):
        self.put("görsel.png")
        self.assertEqual(self.statuses(self.scan('<img src="g%C3%B6rsel.png">')), ["exact"])

    def test_unicode_normalization_not_equal(self):
        self.put("café.png")
        r = self.scan('<img src="cafe\u0301.png">')
        self.assertEqual(r["exit_code"], 2)
        self.assertIn("unicode_candidate", self.codes(r))
        self.assertEqual(r["counts"]["checked"], 0)

    def test_unicode_casefold_is_only_candidate(self):
        self.put("Straße.png")
        r = self.scan('<img src="STRASSE.PNG">')
        self.assertEqual(self.statuses(r), ["case_mismatch"])
        self.assertEqual(r["exit_code"], 1)

    def test_malformed_percent(self):
        r = self.scan('<img src="a%XY.png"><img src="a%.png">')
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(r["exclusions"], {"malformed_percent": 2})

    def test_invalid_percent_utf8(self):
        self.assertIn("invalid_percent_utf8", self.codes(self.scan('<img src="a%FF.png">')))

    def test_encoded_separator_and_delimiter(self):
        for value in ["a%2Fb.png", "a%5Cb.png", "a%3Fb.png", "a%23b.png"]:
            with self.subTest(value=value):
                self.assertIn("encoded_separator_or_delimiter", self.codes(self.scan('<img src="' + value + '">')))

    def test_controls_and_backslash_and_windows_drive(self):
        for value in ["a&#0;.png", "a%00.png", "a\\b.png", "C:/a.png", " a.png", "a.png ", "a\u202e.png"]:
            with self.subTest(value=value):
                self.assertEqual(self.scan('<img src="' + value + '">')["exit_code"], 2)

    def test_remote_protocol_data_fragment_excluded(self):
        r = self.scan('<img src="https://invalid.test/x?secret=hidden"><script src="//invalid.test/a"></script><img src="data:image/png;base64,SECRET"><img src="#frag"><img src="file:///private/path">')
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["counts"]["excluded"], 5)
        self.assertEqual(r["counts"]["checked"], 0)
        for secret in ["invalid.test", "SECRET", "private/path", "hidden"]: self.assertNotIn(secret, json.dumps(r))

    def test_empty_missing_and_query_only(self):
        r = self.scan('<img><img src=""><img src="?v=PRIVATE"><link rel="stylesheet">')
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(r["counts"]["excluded"], 4)

    def test_base_before_or_after_references(self):
        self.put("a.png")
        for html in ['<base href="/x/"><img src="a.png">', '<img src="/a.png"><base href="https://invalid.test">', '<base target="_blank"><img src="a.png">']:
            with self.subTest(html=html):
                r = self.scan(html)
                self.assertEqual(r["exit_code"], 2)
                self.assertEqual(r["counts"]["checked"], 0)
                self.assertEqual(r["exclusions"]["base_element"], 1)

    def test_srcset_is_visible_incomplete(self):
        self.put("a.png")
        r = self.scan('<picture><source srcset="b.png 2x"><img src="a.png" srcset="c.png 3x"></picture>')
        self.assertEqual(r["counts"]["checked"], 1)
        self.assertEqual(r["counts"]["excluded"], 2)
        self.assertEqual(r["exit_code"], 2)

    def test_inline_css_is_visible_incomplete(self):
        r = self.scan('<style>p{background:url(secret.png)}</style><div style="background:url(hidden.png)"></div>')
        self.assertEqual(r["exclusions"], {"inline_css": 2})
        self.assertEqual(r["exit_code"], 2)

    def test_duplicate_attributes_not_checked(self):
        self.put("a.png")
        r = self.scan('<img src="a.png" SRC="b.png">')
        self.assertEqual(r["counts"]["checked"], 0)
        self.assertIn("duplicate_attributes", self.codes(r))

    def test_incomplete_tag(self):
        self.assertIn("incomplete_markup", self.codes(self.scan('<img src="a.png')))

    def test_template_foreign_context_visible(self):
        r = self.scan('<template></template><svg></svg><math></math>')
        self.assertIn("unsupported_markup_context", self.codes(r))
        self.assertEqual(r["exit_code"], 2)

    def test_root_escape(self):
        r = self.scan('<img src="../outside.png"><img src="/%2e%2e/outside.png">')
        self.assertEqual(r["exclusions"], {"root_escape": 2})
        self.assertEqual(r["exit_code"], 2)

    def test_symlink_asset_and_directory_escape(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir(); (outside / "a.png").write_text("PRIVATE")
        (self.root / "linked").symlink_to(outside, target_is_directory=True)
        (self.root / "a.png").symlink_to(outside / "a.png")
        r = self.scan('<img src="linked/a.png"><img src="a.png">')
        self.assertEqual(r["exit_code"], 2)
        self.assertEqual(r["counts"]["checked"], 0)
        self.assertNotIn(str(outside), json.dumps(r))

    def test_symlink_html_not_read(self):
        (self.root / "index.html").symlink_to(TOOL)
        r = self.scan()
        self.assertEqual(r["counts"]["html_read"], 0)
        self.assertIn("symlink_skipped", self.codes(r))

    def test_symlink_root_and_ancestor_rejected(self):
        link = Path(self.tmp.name) / "linked"
        link.symlink_to(self.root, target_is_directory=True)
        for root in [link, link / "child"]:
            self.assertEqual(ac.Scan(ac.Limits()).run(str(root))["exit_code"], 2)

    def test_unreadable_html(self):
        p = self.put("index.html", '<img src="a.png">')
        p.chmod(0)
        try:
            self.assertIn("html_unreadable", self.codes(self.scan()))
        finally:
            p.chmod(0o600)

    def test_invalid_utf8(self):
        self.put("index.html", b"\xff\xfe")
        self.assertIn("html_invalid_utf8", self.codes(self.scan()))

    def test_html_size_limit(self):
        self.assertIn("html_size_limit", self.codes(self.scan("a" * 101, max_html_bytes=100)))

    def test_total_html_size_limit(self):
        self.put("a.html", "a" * 30); self.put("b.html", "b" * 30)
        self.assertIn("total_html_size_limit", self.codes(self.scan(max_total_html_bytes=50)))

    def test_html_count_limit(self):
        self.put("a.html", "hello"); self.put("b.html", "hello")
        self.assertIn("html_count_limit", self.codes(self.scan(max_html=1)))

    def test_entry_limit(self):
        for i in range(6): self.put(str(i) + ".png")
        self.assertIn("entry_limit", self.codes(self.scan("hello", max_entries=4)))

    def test_reference_limit(self):
        r = self.scan('<img src="a.png">' * 4, max_references=3)
        self.assertEqual(r["counts"]["references_total"], 3)
        self.assertIn("reference_limit", self.codes(r))

    def test_base_flood_bounded(self):
        r = self.scan('<base href="/">' * 100, max_references=3)
        self.assertLessEqual(len(r["issues"]), 4)
        self.assertEqual(r["exit_code"], 2)

    def test_depth_limit(self):
        self.put("a/b/c.png")
        self.assertIn("depth_limit", self.codes(self.scan("hello", max_depth=1)))

    def test_path_limit(self):
        self.assertIn("path_limit", self.codes(self.scan('<img src="longfilename.png">', max_path_chars=12)))

    def test_no_html_and_invalid_root(self):
        self.assertIn("no_html", self.codes(self.scan()))
        self.assertEqual(ac.Scan(ac.Limits()).run(str(self.root / "absent"))["exit_code"], 2)

    def test_directory_is_not_asset_file(self):
        (self.root / "images").mkdir()
        self.assertEqual(self.statuses(self.scan('<img src="images/">')), ["not_file"])

    def test_directory_url_suffixes_never_match_regular_file(self):
        self.put("a.png")
        for value in ["a.png/", "a.png/.", "a.png/%2e", "a.png//", "/a.png/."]:
            with self.subTest(value=value):
                r = self.scan('<img src="' + value + '">')
                self.assertEqual(r["exit_code"], 1)
                self.assertEqual(self.statuses(r), ["not_file"])
                self.assertTrue(r["results"][0]["path"].endswith("/"))

    def test_valid_dotdot_root_is_opened_component_by_component(self):
        self.put("index.html", "hello")
        (self.root / "child").mkdir()
        for root in [str(self.root) + "/child/..", str(self.root) + "/./child/../"]:
            with self.subTest(root=root):
                r = ac.Scan(ac.Limits()).run(root)
                self.assertEqual(r["exit_code"], 0)
                self.assertEqual(r["counts"]["html_read"], 1)
        proc = subprocess.run([sys.executable, "-B", str(TOOL), "site/child/..", "--format", "json"], cwd=self.tmp.name, capture_output=True, check=False)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)["counts"]["html_read"], 1)

    def test_exit_two_takes_priority_over_path_findings(self):
        r = self.scan('<img src="missing.png"><img srcset="unsupported.png 2x">')
        self.assertEqual(r["findings"], {"missing": 1})
        self.assertEqual(r["exit_code"], 2)

    def test_json_cli_exit_codes_and_determinism(self):
        for html, expected in [("hello", 0), ('<img src="missing.png">', 1), ('<base href="/">', 2)]:
            self.put("index.html", html)
            cmd = [sys.executable, "-B", str(TOOL), str(self.root), "--format", "json"]
            a = subprocess.run(cmd, capture_output=True, check=False)
            b = subprocess.run(cmd, capture_output=True, check=False)
            self.assertEqual(a.returncode, expected)
            self.assertEqual(a.stdout, b.stdout)
            self.assertEqual(a.stderr, b"")
            r = json.loads(a.stdout)
            self.assertEqual(r["exit_code"], expected)
            self.assertEqual(r["counts"]["references_total"], r["counts"]["checked"] + r["counts"]["excluded"])

    def test_text_cli_and_escape(self):
        self.put("görsel.png")
        self.put("index.html", '<img src="görsel.png"><img src="x&#27;.png">')
        result = subprocess.run([sys.executable, "-B", str(TOOL), str(self.root)], capture_output=True, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b"\x1b", result.stdout)
        result.stdout.decode("ascii")

    def test_invalid_cli_arguments_are_not_echoed(self):
        p = subprocess.run([sys.executable, "-B", str(TOOL), str(self.root), "--format", "\x1b[2JSECRET"], capture_output=True, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(p.stdout, b"")
        for value in [b"\x1b", b"SECRET", str(self.root).encode(), str(TOOL).encode()]:
            self.assertNotIn(value, p.stderr)

    def test_input_hashes_unchanged(self):
        self.put("a.png", b"binary ASSET BODY")
        self.put("index.html", '<img src="a.png"><img src="missing.png">')
        def snapshot():
            return {str(p.relative_to(self.root)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_size, p.stat().st_mtime_ns, p.stat().st_mode)
                    for p in self.root.rglob("*") if p.is_file()}
        before = snapshot(); self.scan(); after = snapshot()
        self.assertEqual(before, after)

    def test_audit_no_network_shell_writes_or_asset_body_reads(self):
        self.put("a.png", b"TOP_SECRET_ASSET_BODY")
        self.put("a.css", b"TOP_SECRET_CSS_BODY")
        self.put("index.html", '<img src="a.png"><link rel="stylesheet" href="a.css"><script src="https://invalid.test/a.js"></script>')
        # Fresh child installs a real audit hook after importing the scanner.
        audit = '''import importlib.util, json, os, sys
spec = importlib.util.spec_from_file_location("assetcase", sys.argv[1])
ac = importlib.util.module_from_spec(spec); sys.modules[spec.name] = ac; spec.loader.exec_module(ac)
events = []
def hook(event, args):
    if event.startswith(("socket.", "subprocess.", "os.system", "os.spawn", "os.exec")):
        raise RuntimeError("network or process attempt")
    if event in ("os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.symlink", "os.link", "os.chmod", "os.truncate", "os.utime"):
        raise RuntimeError("mutation attempt")
    if event == "open":
        path, mode, flags = args
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise RuntimeError("write attempt")
        if not flags & os.O_DIRECTORY and not str(path).endswith((".html", ".htm")):
            raise RuntimeError("asset body read attempt")
        events.append("directory" if flags & os.O_DIRECTORY else "html")
sys.addaudithook(hook)
r = ac.Scan(ac.Limits()).run(sys.argv[2])
print(json.dumps({"exit": r["exit_code"], "events": events, "checked": r["counts"]["checked"]}))
'''
        p = subprocess.run([sys.executable, "-B", "-c", audit, str(TOOL), str(self.root)], capture_output=True, check=False)
        self.assertEqual(p.returncode, 0, p.stderr.decode())
        r = json.loads(p.stdout)
        self.assertEqual(r["exit"], 0)
        self.assertEqual(r["checked"], 2)
        self.assertEqual(r["events"].count("html"), 1)

    def test_platform_without_nofollow_fails_closed(self):
        with patch.object(ac.os, "name", "nt"):
            self.assertIn("platform_unsupported", self.codes(self.scan()))


if __name__ == "__main__":
    unittest.main()

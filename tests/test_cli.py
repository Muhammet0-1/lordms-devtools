"""Gerçek CLI çağrılarıyla güvenlik ve karşılaştırma sözleşmesi testleri."""

import ast
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "compose_volume_check.py"
SENTINEL = "SENTETIK_SIR_ASLA_YANSITMA_9b7c13"
TARGET = "/var/lib/postgresql/data"
MAX_BYTES = 1_048_576
RECORDS = []


def document(name="demo_data", source="dbdata", project="demo_before"):
    return {
        "name": project,
        "services": {"db": {"image": "postgres:17", "volumes": [
            {"type": "volume", "source": source, "target": TARGET, "volume": {}}
        ]}},
        "volumes": {source: {"name": name}},
    }


def fingerprint(path):
    entry = path.lstat()
    result = {"izin": oct(stat.S_IMODE(entry.st_mode)), "mtime_ns": entry.st_mtime_ns}
    if stat.S_ISREG(entry.st_mode):
        try:
            result["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        except PermissionError:
            result["sha256"] = None
            result["hash_erişimi"] = "İzin engeli; ayrı okunabilir önce/sonra doğrulaması gerekir."
        result["boyut_bayt"] = entry.st_size
    else:
        result["tür"] = "düzenli_olmayan"
    return result


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="compose-volume-check-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.before = self.root / "before.json"
        self.after = self.root / "after.json"
        self.write(self.before, document())
        self.write(self.after, document())

    def write(self, path, value):
        if isinstance(value, bytes):
            path.write_bytes(value)
        elif isinstance(value, str):
            path.write_text(value, encoding="utf-8")
        else:
            path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        path.chmod(0o640)
        os.utime(path, ns=(1_760_000_000_123_456_789, 1_760_000_000_123_456_789))

    def run_cli(self, expected=0, *, json_mode=True, append_json=True, arguments=None, label=None):
        arguments = ([str(self.before), str(self.after), "--service", "db", "--target", TARGET]
                     if arguments is None else arguments)
        if json_mode and append_json:
            arguments = [*arguments, "--json"]
        protected = [p for p in (self.before, self.after) if p.exists() or p.is_symlink()]
        before = {p.name: fingerprint(p) for p in protected}
        result = subprocess.run(
            [sys.executable, "-B", str(TOOL), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            timeout=5,
            check=False,
        )
        after = {p.name: fingerprint(p) for p in protected}
        RECORDS.append({
            "test": self.id(), "durum": label or "ana", "beklenen_kod": expected,
            "returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
            "önce": before, "sonra": after, "girdi_korundu": before == after,
        })
        self.assertEqual(result.returncode, expected, (result.stdout, result.stderr))
        self.assertEqual(before, after, "Girdi hash, mtime veya izinleri değişti")
        self.assertNotIn(SENTINEL, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        if json_mode:
            self.assertEqual(result.stderr, "")
            output = json.loads(result.stdout)
            self.assertEqual(set(output), {"durum", "çıkış_kodu", "ileti"})
            self.assertEqual(output["çıkış_kodu"], expected)
            self.assertEqual(output["durum"], {0: "aynı", 1: "farklı", 2: "karar_verilemedi"}[expected])
            self.assertIsInstance(output["ileti"], str)
        elif expected == 2:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr)
        else:
            self.assertTrue(result.stdout)
            self.assertEqual(result.stderr, "")
        return result

    def test_same_and_changed_names_in_both_output_modes(self):
        for mode in (False, True):
            with self.subTest(json=mode, code=0):
                self.write(self.after, document())
                self.run_cli(0, json_mode=mode, label="aynı")
            with self.subTest(json=mode, code=1):
                self.write(self.after, document(name="demo_other"))
                self.run_cli(1, json_mode=mode, label="farklı")

    def test_bundled_demo_files(self):
        demos = TOOL.parent / "demos"
        self.before = demos / "before.json"
        for filename, expected in (("after-same.json", 0), ("after-changed.json", 1)):
            with self.subTest(demo=filename):
                self.after = demos / filename
                self.run_cli(expected, label="paketlenmiş-demo-" + filename)

    def test_logical_source_and_project_changes_keep_fixed_name(self):
        for change in (document(source="different_logical"), document(project="other_project")):
            with self.subTest(change=list(change["volumes"])):
                self.write(self.after, change)
                self.run_cli(0)

    def test_supported_neutral_attributes(self):
        data = document()
        data["services"]["db"]["volumes"][0].update(read_only=True, consistency="consistent", volume={"nocopy": True})
        data["services"]["db"]["volumes"].append({"type": "bind", "source": "/synthetic", "target": "/cache"})
        data["volumes"]["dbdata"].update(driver="local", driver_opts={}, external=False, labels={"demo": "synthetic"})
        self.write(self.after, data)
        self.run_cli(0)

    def test_missing_or_wrong_structures(self):
        cases = [[], {}, {"services": []}, {"services": {}}, {"services": {"db": None}},
                 {"services": {"db": {}}}, {"services": {"db": {"volumes": {}}}}]
        for index, data in enumerate(cases):
            with self.subTest(index=index):
                self.write(self.after, data)
                self.run_cli(2, label=str(index))

    def test_unknown_or_conflicting_unselected_mount(self):
        for mount in ({"type": "mystery", "target": "/other"},
                      {"type": "volume", "source": "dbdata", "target": "/other", "bind": {}},
                      {"type": "bind", "source": "/other", "target": "/cache", SENTINEL: True}):
            with self.subTest(kind=mount["type"]):
                data = document()
                data["services"]["db"]["volumes"].append(mount)
                self.write(self.after, data)
                self.run_cli(2)

    def test_unresolved_or_invalid_name_and_source(self):
        invalid = ("${UNRESOLVED}", "foo\nbar", "a\x00b", "a\ud800b", "two words", "a/b", "_leading", "éname")
        for field in ("name", "source"):
            for value in invalid:
                with self.subTest(field=field, length=len(value)):
                    data = document()
                    if field == "name":
                        data["volumes"]["dbdata"]["name"] = value
                    else:
                        data["services"]["db"]["volumes"][0]["source"] = value
                        data["volumes"][value] = data["volumes"].pop("dbdata")
                    self.write(self.after, json.dumps(data, ensure_ascii=True))
                    self.run_cli(2, label="geçersiz-" + field)

    def test_missing_source_definition_and_name(self):
        cases = []
        for source in (None, "", [], SENTINEL):
            data = document()
            data["services"]["db"]["volumes"][0]["source"] = source
            cases.append(data)
        for definition in ({}, None, {"name": None}, {"name": ""}, {"name": []}, {"name": " "}):
            data = document()
            data["volumes"]["dbdata"] = definition
            cases.append(data)
        data = document()
        del data["volumes"]
        cases.append(data)
        for index, data in enumerate(cases):
            with self.subTest(index=index):
                self.write(self.after, data)
                self.run_cli(2, label=str(index))

    def test_short_anonymous_bind_tmpfs_and_unknown_mounts(self):
        cases = ["dbdata:" + TARGET, {"target": TARGET},
                 {"type": "volume", "target": TARGET},
                 {"type": "bind", "source": SENTINEL, "target": TARGET},
                 {"type": "tmpfs", "target": TARGET},
                 {"type": SENTINEL, "source": "dbdata", "target": TARGET},
                 {"type": "volume", "source": "dbdata", "target": TARGET, SENTINEL: True},
                 {"type": "volume", "source": "dbdata", "target": TARGET, "bind": {}}]
        for index, mount in enumerate(cases):
            with self.subTest(index=index):
                data = document()
                data["services"]["db"]["volumes"] = [mount]
                self.write(self.after, data)
                self.run_cli(2, label=str(index))

    def test_external_custom_driver_and_driver_options(self):
        cases = [{"external": True}, {"external": {}}, {"external": {"name": SENTINEL}},
                 {"external": "false"}, {"external": None}, {"external": 0},
                 {"driver": SENTINEL}, {"driver": None}, {"driver_opts": {"device": SENTINEL}},
                 {"driver_opts": None}, {"driver_opts": []}, {SENTINEL: True}, {"labels": []}]
        for index, changes in enumerate(cases):
            with self.subTest(index=index):
                data = document()
                data["volumes"]["dbdata"].update(changes)
                self.write(self.after, data)
                self.run_cli(2, label=str(index))

    def test_volume_options_and_conflicting_mount_fields(self):
        cases = [{"volume": {"subpath": SENTINEL}}, {"volume": {"subpath": ""}},
                 {"volume": {SENTINEL: True}}, {"volume": None}, {"volume": []},
                 {"volume": {"nocopy": 1}}, {"read_only": "false"}, {"consistency": SENTINEL}]
        for index, changes in enumerate(cases):
            with self.subTest(index=index):
                data = document()
                data["services"]["db"]["volumes"][0].update(changes)
                self.write(self.after, data)
                self.run_cli(2, label=str(index))

    def test_duplicate_targets_and_aliases(self):
        for alias in (TARGET, TARGET + "/", "/var/lib/postgresql/x/../data",
                      "//var/lib/postgresql/data", "/var//lib/postgresql/data", "/var/./lib/postgresql/data"):
            with self.subTest(alias=alias):
                data = document()
                data["services"]["db"]["volumes"].append({"type": "bind", "source": SENTINEL, "target": alias})
                self.write(self.after, data)
                self.run_cli(2, label=alias)

    def test_missing_nonstring_and_relative_targets(self):
        for target in (None, [], "relative", "", "/x/../elsewhere", "/cache/"):
            with self.subTest(target=target):
                data = document()
                data["services"]["db"]["volumes"].append({"type": "volume", "source": "dbdata", "target": target})
                self.write(self.after, data)
                self.run_cli(2)

    def test_missing_selected_target(self):
        data = document()
        data["services"]["db"]["volumes"][0]["target"] = "/elsewhere"
        self.write(self.after, data)
        self.run_cli(2)

    def test_all_objects_reject_duplicate_keys_even_unselected(self):
        for raw in ('{"services":{},"services":{}}',
                    '{"services":{},"x":{"' + SENTINEL + '":1,"' + SENTINEL + '":2}}',
                    '{"services":{},"x":[{"a":1,"a":2}]}',
                    '{"services":{},"x":{"a":1,"\\u0061":2}}'):
            with self.subTest(raw_length=len(raw)):
                self.write(self.after, raw)
                self.run_cli(2)

    def test_invalid_utf8_json_and_bom(self):
        for raw in (b"\xff" + SENTINEL.encode(), b"\xef\xbb\xbf{}", b"{", b"null", b"{} {}", b'{"a":01}',
                    b'{"a":"\\ud800"', b'{"a": "' + SENTINEL.encode() + b'",}', b"\x00"):
            with self.subTest(raw_length=len(raw)):
                self.write(self.after, raw)
                self.run_cli(2)

    def test_nonfinite_and_oversized_integers(self):
        for value in ("NaN", "Infinity", "-Infinity", "1e9999", "-1e9999", "9" * 129, "-" + "9" * 129, "9" * 5000):
            with self.subTest(length=len(value)):
                raw = json.dumps(document())[:-1] + ',"x":' + value + "}"
                self.write(self.after, raw)
                self.run_cli(2, label="sayı-" + str(len(value)))

    def test_integer_limit_boundary(self):
        for value in ("9" * 128, "-" + "9" * 128):
            with self.subTest(negative=value.startswith("-")):
                self.write(self.after, json.dumps(document())[:-1] + ',"x":' + value + "}")
                self.run_cli(0)

    def test_depth_boundary_and_strings(self):
        for depth, code in ((64, 0), (65, 2), (2000, 2)):
            with self.subTest(depth=depth):
                # Kök nesne=1; x değerindeki kapsayıcılar derinliği artırır.
                raw = json.dumps(document())[:-1] + ',"x":' + "[" * (depth - 1) + "0" + "]" * (depth - 1) + "}"
                self.write(self.after, raw)
                self.run_cli(code, label="derinlik-" + str(depth))
        data = document()
        data["x"] = '[{"\\' * 200
        self.write(self.after, data)
        self.run_cli(0, label="dizge-içi-parantez")

    def test_one_mebibyte_boundary(self):
        raw = json.dumps(document()).encode()
        self.write(self.after, raw + b" " * (MAX_BYTES - len(raw)))
        self.run_cli(0, label="tam-1-MiB")
        self.write(self.after, raw + b" " * (MAX_BYTES + 1 - len(raw)))
        self.run_cli(2, label="1-MiB-artı-1")

    def test_directories_missing_files_symlinks_and_fifo(self):
        self.after.unlink()
        self.run_cli(2, label="eksik-dosya")
        self.after.mkdir()
        self.run_cli(2, label="dizin")
        self.after.rmdir()
        if hasattr(os, "O_NOFOLLOW"):
            self.after.symlink_to(self.before)
            self.run_cli(2, label="sembolik-bağ")
            self.after.unlink()
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.after, 0o600)
            self.run_cli(2, label="fifo-beklemesiz")

    def test_actual_read_permission_error(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("Root izin engelini aşabildiğinden okunamaz dosya testi yapılamaz")
        before = fingerprint(self.after)
        self.after.chmod(0)
        try:
            self.run_cli(2, label="okuma-izni-yok")
        finally:
            self.after.chmod(0o640)
        after = fingerprint(self.after)
        self.assertEqual(before, after)
        RECORDS[-1]["izin_engeli_hash_önce"] = before
        RECORDS[-1]["izin_engeli_hash_sonra"] = after

    def test_errors_in_before_input_preserve_both_inputs(self):
        for raw in (b"broken", b"x" * (MAX_BYTES + 1)):
            with self.subTest(length=len(raw)):
                self.write(self.before, raw)
                self.run_cli(2)

    def test_argument_errors_in_both_modes(self):
        base = [str(self.before), str(self.after), "--service", "db", "--target", TARGET]
        cases = [[], base[:-2], [*base, "--unknown-" + SENTINEL],
                 [*base, "--service", SENTINEL], [*base, "--target", "/x"],
                 [*base, "--serv", SENTINEL], [*base, SENTINEL],
                 [str(self.before), str(self.after), "--service", "", "--target", TARGET]]
        for mode in (False, True):
            for index, arguments in enumerate(cases):
                with self.subTest(json=mode, index=index):
                    self.run_cli(2, json_mode=mode, arguments=arguments, label="argüman-" + str(index))

    def test_noncanonical_argument_target(self):
        for target in (TARGET + "/", "//data", "/x/../data", "/data//x", "relative"):
            with self.subTest(target=target):
                self.run_cli(2, arguments=[str(self.before), str(self.after), "--service", "db", "--target", target])

    def test_json_flag_argument_errors_still_emit_json(self):
        for flag in ("--json=true", "--json=false", "--json=" + SENTINEL):
            with self.subTest(flag_length=len(flag)):
                arguments = [str(self.before), str(self.after), "--service", "db", "--target", TARGET, flag]
                self.run_cli(2, append_json=False, arguments=arguments, label="json-seçeneği-değer-hatası")

    def test_service_target_paths_source_name_and_raw_data_are_not_reflected(self):
        private_target = "/" + SENTINEL
        data = document(name=SENTINEL, source=SENTINEL, project=SENTINEL)
        data["services"][SENTINEL] = data["services"].pop("db")
        data["services"][SENTINEL]["volumes"][0]["target"] = private_target
        data["services"][SENTINEL]["environment"] = {"TOKEN": SENTINEL}
        private_before = self.root / (SENTINEL + "-before.json")
        private_after = self.root / (SENTINEL + "-after.json")
        self.write(private_before, data)
        self.write(private_after, data)
        self.before, self.after = private_before, private_after
        arguments = [str(self.before), str(self.after), "--service", SENTINEL, "--target", private_target]
        self.run_cli(0, arguments=arguments, label="tüm-özel-alanlar-aynı")
        data["volumes"][SENTINEL]["name"] = SENTINEL + "_different"
        self.write(self.after, data)
        self.run_cli(1, arguments=arguments, label="tüm-özel-alanlar-farklı")
        self.write(self.after, '{"' + SENTINEL + '":')
        self.run_cli(2, arguments=arguments, label="tüm-özel-alanlar-bozuk")
        self.after.unlink()
        self.run_cli(2, arguments=arguments, label="özel-dosya-yolu-eksik")

    def test_help_is_safe_and_successful(self):
        result = self.run_cli(0, json_mode=False, arguments=["--help"], label="yardım")
        self.assertIn("1.048.576", result.stdout)
        self.assertIn("128", result.stdout)
        self.assertNotIn("usage:", result.stdout)
        self.assertNotIn("positional arguments:", result.stdout)
        self.assertNotIn("options:", result.stdout)

    def test_single_file_stdlib_readonly_static_boundary(self):
        tree = ast.parse(TOOL.read_text(encoding="utf-8"))
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imports.add(node.module)
        self.assertEqual(imports, {"argparse", "json", "math", "os", "posixpath", "re", "stat", "sys"})
        forbidden = {"system", "popen", "spawn", "execv", "execve", "remove", "unlink", "rmdir", "mkdir",
                     "makedirs", "rename", "chmod", "chown", "utime", "write", "write_bytes", "write_text"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                self.assertNotIn(node.func.attr, forbidden)
                if isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                    self.assertNotEqual(node.func.attr, "replace")
        open_calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                      and isinstance(node.func, ast.Attribute) and node.func.attr == "open"]
        self.assertEqual(len(open_calls), 1)
        source = TOOL.read_text(encoding="utf-8")
        self.assertIn("flags = os.O_RDONLY", source)
        for flag in ("O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND"):
            self.assertNotIn(flag, source)


def tearDownModule():
    destination = os.environ.get("CVC_TEST_EVIDENCE")
    if destination:
        Path(destination).write_text(json.dumps(RECORDS, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()

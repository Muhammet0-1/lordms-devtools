"""Public CLI acceptance tests. Fixtures are synthetic and temporary."""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "json_response_diff.py"


class CLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = pathlib.Path(self.temp.name)

    def run_cli(self, left, right, *args, fmt="json"):
        paths = [self.base / "left.json", self.base / "right.json"]
        for path, value in zip(paths, (left, right)):
            path.write_bytes(value if isinstance(value, bytes) else value.encode("utf-8"))
        before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
        result = subprocess.run(
            [sys.executable, str(CLI), *map(str, paths), "--format", fmt, *args],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(before, [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths])
        return result

    def test_object_key_order_does_not_change_result(self):
        result = self.run_cli('{"b":2,"a":{"y":false,"x":null}}',
                              '{"a":{"x":null,"y":false},"b":2}')
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "equal")
        self.assertTrue(report["complete"])
        self.assertEqual(report["differences"], [])

    def test_missing_null_boolean_and_number_categories_are_distinct(self):
        result = self.run_cli('{"gone":null,"flag":false,"n":1}',
                              '{"new":null,"flag":0,"n":1.0}')
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertEqual([(d["kind"], d["path"]) for d in report["differences"]],
                         [("changed", "/flag"), ("removed", "/gone"),
                          ("changed", "/n"), ("added", "/new")])
        self.assertEqual(report["differences"][0]["before"], {"type": "boolean", "value": False})
        self.assertEqual(report["differences"][2]["before"], {"type": "integer", "value": "1"})
        self.assertEqual(report["differences"][2]["after"], {"type": "decimal", "value": "1.0"})
        self.assertNotIn("after", report["differences"][1])
        self.assertEqual(report["direction"], "left_to_right")


    def error(self, left, right, code, *args):
        result = self.run_cli(left, right, *args)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "error")
        self.assertFalse(report["complete"])
        self.assertEqual(report["error"]["code"], code)
        self.assertNotIn("differences", report)
        self.assertNotIn("Traceback", result.stderr)

    def test_nested_arrays_and_pointer_escaping(self):
        result = self.run_cli('{"a/b":{"~key":[1,{"x":2}]},"tail":[0]}',
                              '{"tail":[0,4],"a/b":{"~key":[2,{"x":1}]}}')
        self.assertEqual(result.returncode, 1)
        self.assertEqual([(d["kind"],d["path"]) for d in json.loads(result.stdout)["differences"]],
                         [("changed","/a~1b/~0key/0"),("changed","/a~1b/~0key/1/x"),("added","/tail/1")])

    def test_reordered_array_is_a_difference(self):
        result = self.run_cli('[1,2]', '[2,1]')
        self.assertEqual(result.returncode, 1)
        self.assertEqual([d["path"] for d in json.loads(result.stdout)["differences"]], ["/0","/1"])

    def test_array_removal_uses_original_left_index(self):
        result = self.run_cli('[1,2]', '[1]')
        self.assertEqual(json.loads(result.stdout)["differences"],
                         [{"kind":"removed","path":"/1","before":{"type":"integer","value":"2"}}])

    def test_exact_exclusion_no_implicit_identity_exclusions(self):
        left = '{"owner":1,"tenant":1,"id":1,"request_id":1,"nested":{"id":1},"id2":1}'
        right = '{"owner":2,"tenant":2,"id":2,"request_id":2,"nested":{"id":2},"id2":2}'
        result = self.run_cli(left, right)
        self.assertEqual(len(json.loads(result.stdout)["differences"]), 6)
        result = self.run_cli(left, right, '--exclude', '/id')
        self.assertEqual([d["path"] for d in json.loads(result.stdout)["differences"]],
                         ['/id2','/nested/id','/owner','/request_id','/tenant'])

    def test_selected_escaped_path_is_the_only_exclusion(self):
        result = self.run_cli('{"a/b":1,"a":{"b":1},"~x":1}',
                              '{"a/b":2,"a":{"b":2},"~x":2}', '--exclude', '/a~1b')
        self.assertEqual([d["path"] for d in json.loads(result.stdout)["differences"]], ['/a/b','/~0x'])

    def test_explicit_container_exclusion_skips_its_value(self):
        result = self.run_cli('{"a":{"x":1}}', '{"a":{"x":2}}', '--exclude', '/a')
        self.assertEqual(result.returncode, 0)

    def test_descendant_exclusion_does_not_hide_removed_ancestor(self):
        result = self.run_cli('{"a":{"x":1}}', '{}', '--exclude', '/a/x')
        self.assertEqual(json.loads(result.stdout)["differences"],
                         [{"kind":"removed","path":"/a","before":{"type":"object","size":1}}])

    def test_unknown_exclusion_and_wildcard_are_literal(self):
        result = self.run_cli('{"id":1}', '{"id":2}', '--exclude','/*','--exclude','/absent')
        self.assertEqual(result.returncode, 1)

    def test_root_pointer_and_empty_key_are_distinct(self):
        result = self.run_cli('{"":1,"x":1}', '{"":2,"x":2}', '--exclude','/')
        self.assertEqual([d["path"] for d in json.loads(result.stdout)["differences"]], ['/x'])
        result = self.run_cli('1', '2', '--exclude', '')
        self.assertEqual(result.returncode, 0)
        result = self.run_cli('1', '2')
        self.assertEqual(json.loads(result.stdout)["differences"][0]["path"], '')

    def test_numeric_precision_without_binary_float_rounding(self):
        result = self.run_cli('[9007199254740993,0.100000000000000000000000001]',
                              '[9007199254740992,0.100000000000000000000000002]')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(json.loads(result.stdout)["differences"]), 2)

    def test_decimal_spellings_and_signed_zero_are_numeric_equivalents(self):
        result = self.run_cli('[1.0,1e0,-0,-0.0]', '[1.00,1.0,0,0.0]')
        self.assertEqual(result.returncode, 0)

    def test_false_zero_and_integer_decimal_each_fail_independently(self):
        for before, after in [('false','0'),('true','1'),('1','1.0'),('{}','null'),('[]','{}'),('"1"','1')]:
            with self.subTest(before=before,after=after):
                result = self.run_cli(before, after)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(len(json.loads(result.stdout)["differences"]), 1)

    def test_deterministic_json_and_text_outputs(self):
        for fmt in ['json', 'text']:
            first = self.run_cli('{"z":1,"a":1}', '{"a":2,"z":2}',fmt=fmt)
            for _ in range(2):
                next_result = self.run_cli('{"a":1,"z":1}', '{"z":2,"a":2}',fmt=fmt)
                self.assertEqual(first.stdout, next_result.stdout)
            self.assertEqual(first.stderr, '')

    def test_text_direction_and_terminal_controls_are_escaped(self):
        result = self.run_cli('{"x\\u001b[31m":1}', '{"x\\u001b[31m":2}', fmt='text')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Direction: left -> right', result.stdout)
        self.assertIn('CHANGED "/x\\u001b[31m"', result.stdout)
        self.assertNotIn(chr(27), result.stdout)

    def test_invalid_json_grammar_is_rejected(self):
        for value in ['', '{', '{"a":1,}', '[1,]', '01', '1 2', '/*comment*/{}', '{"a":}', '"bad\nstring"']:
            with self.subTest(value=value):
                self.error(value, '{}', 'invalid_json')

    def test_duplicate_keys_including_escaped_equivalent_are_rejected(self):
        for value in ['{"a":1,"a":2}', '{"outer":{"a":1,"a":1}}', '{"a":1,"\\u0061":2}']:
            with self.subTest(value=value):
                self.error('{}', value, 'duplicate_key')

    def test_nan_and_infinities_are_rejected(self):
        for value in ['NaN','Infinity','-Infinity','[NaN]','{"n":Infinity}']:
            with self.subTest(value=value):
                self.error(value,'{}','non_finite')

    def test_invalid_utf8_and_bom_are_rejected(self):
        self.error(b'{"x":"\xff"}', '{}', 'invalid_utf8')
        self.error(b'\xef\xbb\xbf{}', '{}', 'invalid_json')

    def test_surrogate_rules(self):
        for value in ['"\\ud800"','{"\\udfff":1}']:
            self.error(value,'{}','invalid_unicode')
        result = self.run_cli('"\\ud83d\\ude00"', '"😀"')
        self.assertEqual(result.returncode, 0)

    def test_depth_boundary_and_strings_containing_brackets(self):
        value = '[' * 64 + '"[[["' + ']' * 64
        self.assertEqual(self.run_cli(value, value).returncode, 0)
        self.error('[' * 65 + '0' + ']' * 65, '{}', 'depth_limit')

    def test_byte_limit_boundary(self):
        value = b'"' + b'a' * (4*1024*1024-2) + b'"'
        self.assertEqual(self.run_cli(value, value).returncode, 0)
        self.error(value + b' ', '{}', 'size_limit')

    def test_token_limit_boundary(self):
        value = '[' + ','.join(['0'] * 99_999) + ']'
        self.assertEqual(self.run_cli(value, value).returncode, 0)
        self.error('[' + ','.join(['0'] * 100_000) + ']', '{}', 'token_limit')

    def test_number_limits(self):
        self.assertEqual(self.run_cli('1' * 128, '1' * 128).returncode, 0)
        self.error('1' * 129, '{}', 'number_limit')
        self.error('1e10001', '{}', 'number_limit')
        self.error('1e-10001', '{}', 'number_limit')
        self.assertEqual(self.run_cli('1e10000', '1.0e10000').returncode, 0)

    def test_difference_limit_has_no_partial_result(self):
        left = '[' + ','.join(['0'] * 10_000) + ']'
        right = '[' + ','.join(['1'] * 10_000) + ']'
        result = self.run_cli(left, right)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(json.loads(result.stdout)["differences"]), 10_000)
        self.error(left[:-1] + ',0]', right[:-1] + ',1]', 'difference_limit')

    def test_output_limit_has_no_partial_result(self):
        # Two valid sub-4-MiB files; ASCII-escaped values expand beyond the 8-MiB report cap.
        left = json.dumps(['界' * 350_000] * 2, ensure_ascii=False)
        right = json.dumps(['語' * 350_000] * 2, ensure_ascii=False)
        self.error(left, right, 'output_limit')

    def test_long_common_pointer_prefix_is_bounded(self):
        prefix = 'x' * 100_000
        left = json.dumps({prefix: {str(i): 0 for i in range(1000)}})
        right = json.dumps({prefix: {str(i): 1 for i in range(1000)}})
        self.error(left, right, 'output_limit')
        result=self.run_cli(left, right, fmt='text')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')
        self.assertIn('output_limit', result.stderr)

    def test_exclusions_cannot_hide_invalid_input(self):
        self.error('{"id":NaN}', '{}', 'non_finite', '--exclude','/id')
        self.error('{}', '{"x":1,"x":2}', 'duplicate_key', '--exclude','')

    def test_invalid_exclusions_and_limit(self):
        for pointer in ['id','/x~','/x~2','#/id','x/y','/'+'a'*1024]:
            with self.subTest(pointer=pointer[:20]):
                self.error('{}','{}','usage','--exclude',pointer)
        self.error('{}','{}','usage', *(['--exclude','/x']*101))

    def test_missing_directory_and_permission_denied_inputs(self):
        valid = self.base/'valid.json'
        valid.write_text('{}')
        for target, code in [(self.base/'absent.json', 'input_io'), (self.base,'not_regular_file')]:
            result = subprocess.run([sys.executable,str(CLI),str(valid),str(target),'--format','json'],capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stdout)['error']['code'], code)
        denied=self.base/'denied.json'
        denied.write_text('{}')
        denied.chmod(0)
        self.addCleanup(denied.chmod, 0o600)
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            self.skipTest('Permission-denied check needs a non-root account; other I/O cases ran.')
        result = subprocess.run([sys.executable,str(CLI),str(valid),str(denied),'--format','json'],capture_output=True,text=True,timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Permission denied',json.loads(result.stdout)['error']['message'])
        self.assertEqual(valid.read_text(),'{}')

    @unittest.skipUnless(hasattr(os,'mkfifo'),'POSIX FIFO only')
    def test_fifo_is_rejected_without_blocking(self):
        fifo=self.base/'pipe'
        os.mkfifo(fifo)
        result=subprocess.run([sys.executable,str(CLI),str(fifo),str(fifo),'--format','json'],capture_output=True,text=True,timeout=3)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)['error']['code'],'not_regular_file')

    def test_help_version_and_usage_errors(self):
        for option in ['--help','--version']:
            result=subprocess.run([sys.executable,str(CLI),option],capture_output=True,text=True,timeout=3)
            self.assertEqual(result.returncode, 0)
            self.assertIn('JSON',result.stdout)
        result=subprocess.run([sys.executable,str(CLI),'--help'],capture_output=True,text=True)
        for text in ['--exclude','--format','Exit codes:','4 MiB','1.0']:
            self.assertIn(text,' '.join(result.stdout.split()))
        for args in [[], ['--format','json'], ['--format=json','--unknown'],['x','y','--output','z']]:
            result=subprocess.run([sys.executable,str(CLI),*args],capture_output=True,text=True,timeout=3)
            self.assertEqual(result.returncode, 2)
            self.assertNotIn('Traceback',result.stderr)
            if any('json' in arg for arg in args):
                self.assertEqual(json.loads(result.stdout)['error']['code'],'usage')
            else:
                self.assertIn('ERROR [usage]',result.stderr)

    def test_default_text_error_stream_and_no_created_output_files(self):
        result=self.run_cli('{}','{}',fmt='text')
        self.assertEqual(result.returncode, 0)
        self.assertIn('EQUAL',result.stdout)
        result=self.run_cli('{','{}',fmt='text')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout,'')
        self.assertIn('line 1, column 2',result.stderr)
        self.assertEqual(sorted(p.name for p in self.base.iterdir()),['left.json','right.json'])

    @unittest.skipUnless(os.name=='posix','POSIX pipe behavior only')
    def test_closed_output_pipe_returns_error(self):
        left=self.base/'left.json'; right=self.base/'right.json'
        left.write_text('[0,0]'); right.write_text('[1,1]')
        read_fd, write_fd = os.pipe()
        os.close(read_fd)
        try:
            result=subprocess.run([sys.executable,str(CLI),str(left),str(right)],stdout=write_fd,stderr=subprocess.PIPE,timeout=3)
            self.assertEqual(result.returncode, 2)
        finally:
            os.close(write_fd)


if __name__ == "__main__":
    unittest.main()

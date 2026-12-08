"""Independent AssetCase acceptance probes. No production source mutations."""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / 'assetcase.py'

class Adversarial(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='qa-case-')
        self.base = Path(self.temp.name)
        self.root = self.base/'site';self.root.mkdir()
    def tearDown(self): self.temp.cleanup()
    def put(self,path,data=b'ASSET_BODY_SENTINEL'):
        p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(data.encode() if isinstance(data,str) else data);return p
    def run_scan(self,html=None,root=None):
        if html is not None:self.put('index.html',html)
        p=subprocess.run([sys.executable,'-B',str(TOOL),str(root or self.root),'--format','json'],capture_output=True,text=True,timeout=12)
        self.assertEqual(p.stderr,'')
        r=json.loads(p.stdout);self.assertEqual(r['exit_code'],p.returncode)
        self.assertEqual(r['counts']['references_total'],r['counts']['checked']+r['counts']['excluded'])
        return r
    def codes(self,r):return {x['code'] for x in r['issues']}
    def status(self,r):return [x['status'] for x in r['results']]
    def test_exact_file_blocks_case_variant_directory(self):
        self.put('assets');self.put('Assets/a.png')
        r=self.run_scan('<img src="assets/a.png">')
        self.assertEqual(self.status(r),['missing']);self.assertEqual(r['exit_code'],1)
    def test_exact_directory_blocks_alternative_case_subtree(self):
        self.put('assets/other.png');self.put('Assets/a.png')
        r=self.run_scan('<img src="assets/a.png">')
        self.assertEqual(self.status(r),['missing'])
    def test_ambiguous_parent_includes_file_and_directory(self):
        self.put('Assets/a.png');self.put('assets')
        r=self.run_scan('<img src="ASSETS/a.png">')
        self.assertEqual(self.status(r),['ambiguous']);self.assertEqual(r['results'][0]['candidate_count'],2)
    def test_case_parent_then_missing_child_remains_finding(self):
        self.put('Assets/exists.png')
        r=self.run_scan('<img src="assets/missing.png">')
        self.assertEqual(self.status(r),['missing']);self.assertEqual(r['exit_code'],1)
    def test_many_ambiguous_candidates_capped_without_guess(self):
        values=[]
        for bits in itertools.product([0,1],repeat=4):
            s=''.join(c.upper() if b else c for c,b in zip('logo',bits))+'.png'
            if s!='LOGO.png':values.append(s)
        for n in values:self.put(n)
        r=self.run_scan('<img src="LOGO.png">')
        self.assertEqual(r['results'][0]['status'],'ambiguous')
        self.assertEqual(r['results'][0]['candidate_count'],15)
        self.assertEqual(len(r['results'][0]['candidates']),8)
    def test_percent_decoded_once_not_recursively(self):
        self.put('%2e%2e.png')
        r=self.run_scan('<img src="%252e%252e.png">')
        self.assertEqual(self.status(r),['exact'])
    def test_percent_lower_hex_unicode_and_plus(self):
        self.put('İ + é.png')
        r=self.run_scan('<img src="%c4%b0%20+%20%c3%a9.png?secret=DO_NOT_ECHO#fragmentSECRET">')
        self.assertEqual(self.status(r),['exact'])
        self.assertNotIn('DO_NOT_ECHO',json.dumps(r));self.assertNotIn('fragmentSECRET',json.dumps(r))
    def test_unicode_nfd_exact_is_not_normalized(self):
        self.put('e\u0301.png');self.put('é.png')
        r=self.run_scan('<img src="e\u0301.png">')
        self.assertEqual(self.status(r),['exact'])
    def test_unicode_normalization_parent_incomplete_takes_priority(self):
        self.put('Café/a.png')
        r=self.run_scan('<img src="Cafe\u0301/a.png"><img src="missing.png">')
        self.assertIn('unicode_candidate',self.codes(r));self.assertEqual(r['exit_code'],2)
        self.assertEqual(r['findings'],{'missing':1})
    def test_casefold_expansion_ambiguity_explicit(self):
        self.put('Straße.png');self.put('strasse.PNG')
        r=self.run_scan('<img src="STRASSE.PNG">')
        self.assertEqual(self.status(r),['ambiguous']);self.assertEqual(r['exit_code'],1)
    def test_query_encoded_delimiter_path_not_reported(self):
        r=self.run_scan('<img src="a%3fSECRET.png?TOKEN=DO_NOT_ECHO">')
        self.assertEqual(r['exit_code'],2);self.assertNotIn('SECRET',json.dumps(r));self.assertNotIn('TOKEN',json.dumps(r))
    def test_percent_overlong_and_surrogate_rejected(self):
        r=self.run_scan('<img src="%c0%af.png"><img src="%ed%a0%80.png">')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['excluded'],2)
    def test_percent_dotdot_outside_root_with_query(self):
        r=self.run_scan('<img src="/%2E%2e/private.png?SECRET=1">')
        self.assertIn('root_escape',self.codes(r));self.assertNotIn('private.png',json.dumps(r))
    def test_dangling_symlink_not_missing(self):
        (self.root/'lost.png').symlink_to(self.base/'absent')
        r=self.run_scan('<img src="lost.png">')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['checked'],0)
        self.assertIn('unsupported_entry',self.codes(r))
    def test_symlink_to_html_is_never_read(self):
        target=self.base/'secret.html';target.write_text('<img src="SENSITIVE.png">')
        (self.root/'other.html').symlink_to(target)
        r=self.run_scan('<img src="other.html">')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['html_read'],1)
        self.assertNotIn('SENSITIVE',json.dumps(r))
    def test_fifo_asset_is_never_opened(self):
        os.mkfifo(self.root/'pipe.png')
        r=self.run_scan('<img src="pipe.png">')
        self.assertEqual(r['exit_code'],2);self.assertIn('special_entry_skipped',self.codes(r))
    def test_unreferenced_symlink_still_incomplete(self):
        (self.root/'unused').symlink_to(self.base/'outside')
        r=self.run_scan('<p>No references</p>')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['checked'],0)
    def test_base_after_external_keeps_external_count(self):
        self.put('a.png')
        r=self.run_scan('<img src="data:image/png;base64,SECRET"><img src="/a.png"><base href="https://invalid.test/">')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['checked'],0)
        self.assertEqual(r['counts']['excluded'],2);self.assertNotIn('invalid.test',json.dumps(r));self.assertNotIn('SECRET',json.dumps(r))
    def test_empty_srcset_visible_with_case_finding(self):
        self.put('A.png')
        r=self.run_scan('<img src="a.png" srcset="">')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['findings'],{'case_mismatch':1})
    def test_valid_rawtext_contexts_do_not_create_fake_refs(self):
        self.put('a.png')
        r=self.run_scan('<title><img src="missing-title.png"></title><textarea><base href="x"><img src="missing-textarea.png"></textarea><xmp><img src="missing-xmp.png"></xmp><img src="a.png">')
        self.assertEqual(r['exit_code'],0);self.assertEqual(self.status(r),['exact'])
    def test_comment_and_script_strings_do_not_create_refs(self):
        self.put('a.png')
        r=self.run_scan('<!--<base href="x"><img src="hidden.png">--><script>let s=\'<img src="hidden2.png">\';</script><img src="a.png">')
        self.assertEqual(r['exit_code'],0);self.assertEqual(self.status(r),['exact'])
    def test_uppercase_html_extension_and_bom(self):
        self.put('a.png');self.put('PAGE.HTM',b'\xef\xbb\xbf<img src="a.png">')
        r=self.run_scan();self.assertEqual(r['exit_code'],0);self.assertEqual(r['counts']['html_read'],1)
    def test_invalid_filename_bytes_never_reach_terminal(self):
        os.close(os.open(os.fsencode(self.root)+b'/bad\xff.png',os.O_CREAT|os.O_WRONLY,0o600))
        r=self.run_scan('<p>hello</p>');self.assertEqual(r['exit_code'],2)
        self.assertIn('unsupported_entry_name',self.codes(r));self.assertNotIn('bad',json.dumps(r))
    def test_empty_html_still_supported_scan(self):
        r=self.run_scan('');self.assertEqual(r['exit_code'],0)
        self.assertEqual(r['counts']['html_read'],1);self.assertEqual(r['counts']['checked'],0)
    def test_trailing_slash_must_not_equal_regular_file(self):
        self.put('a.png')
        r=self.run_scan('<img src="a.png/">')
        self.assertNotEqual(r['exit_code'],0)
        self.assertNotIn('exact',self.status(r))
    def test_trailing_dot_directory_url_must_not_equal_file(self):
        self.put('a.png')
        r=self.run_scan('<img src="a.png/.">')
        self.assertNotEqual(r['exit_code'],0);self.assertNotIn('exact',self.status(r))
    def test_cancelled_symlink_root_component_rejected(self):
        self.put('index.html','<p>inner site</p>')
        outside=self.base/'outside';outside.mkdir();(outside/'sub').mkdir()
        (self.root/'link').symlink_to(outside/'sub',target_is_directory=True)
        r=self.run_scan(root=str(self.root/'link')+'/..')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['html_read'],0)
    def test_cancelled_missing_root_component_rejected(self):
        self.put('index.html','<p>inner site</p>')
        r=self.run_scan(root=str(self.root/'nonexistent')+'/..')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['html_read'],0)
    def test_cancelled_file_root_component_rejected(self):
        self.put('index.html','<p>inner site</p>');self.put('ordinary-file')
        r=self.run_scan(root=str(self.root/'ordinary-file')+'/..')
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['html_read'],0)
    def test_default_reference_limit_not_only_injected_limits(self):
        r=self.run_scan('<img src="missing.png">'*20001)
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['references_total'],20000)
        self.assertIn('reference_limit',self.codes(r));self.assertEqual(r['findings'],{'missing':20000})
    def test_default_parser_issue_flood_is_bounded(self):
        r=self.run_scan('<base href="/">'*20001)
        self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['references_total'],0)
        self.assertLessEqual(len(r['issues']),20001);self.assertIn('reference_limit',self.codes(r))
    def test_default_html_byte_limit(self):
        self.put('index.html',b'a'*(2*1024*1024+1))
        r=self.run_scan();self.assertEqual(r['exit_code'],2)
        self.assertIn('html_size_limit',self.codes(r));self.assertEqual(r['counts']['html_read'],0)
    def test_unreadable_directory_is_incomplete_not_missing_only(self):
        p=self.put('secret/other.html','<img src="private.png">').parent;p.chmod(0)
        try:
            r=self.run_scan('<img src="secret/a.png">')
            self.assertEqual(r['exit_code'],2);self.assertEqual(r['counts']['html_read'],1)
            self.assertIn('directory_unreadable',self.codes(r));self.assertNotIn('private.png',json.dumps(r))
        finally:p.chmod(0o700)
    def test_source_input_hash_and_metadata_unchanged_complex_fixture(self):
        self.put('Assets/a.png',b'BINARY_SECRET');self.put('css/a.css','url(SECRET)');self.put('js/a.js','SECRET')
        self.put('index.html','<img src="Assets/a.png"><link rel="stylesheet" href="css/a.css"><script src="js/a.js"></script>')
        def snap():return {p.relative_to(self.root).as_posix():(hashlib.sha256(p.read_bytes()).hexdigest(),p.stat().st_mode,p.stat().st_size,p.stat().st_mtime_ns) for p in self.root.rglob('*') if p.is_file()}
        before=snap();a=self.run_scan();b=self.run_scan();self.assertEqual(a,b);self.assertEqual(before,snap())
    def test_audit_rejects_network_process_write_and_nonhtml_opens(self):
        self.put('Assets/Hero.PNG');self.put('css/site.css');self.put('js/APP.js')
        self.put('PAGE.HTM','<img src="Assets/Hero.PNG"><link rel="stylesheet" href="css/site.css"><script src="js/APP.js"></script><img src="https://invalid.test/a"><img src="data:image/png,SECRET"><script src="//invalid.test/a"></script>')
        code='''import importlib.util,json,os,stat,sys
+spec=importlib.util.spec_from_file_location("assetcase",sys.argv[1]);ac=importlib.util.module_from_spec(spec);sys.modules[spec.name]=ac;spec.loader.exec_module(ac)
+expected=os.stat(sys.argv[2]+"/PAGE.HTM");real_read=os.read;events=[]
+def guarded_read(fd,n):
+ st=os.fstat(fd)
+ assert (st.st_dev,st.st_ino)==(expected.st_dev,expected.st_ino),"non-HTML body read"
+ return real_read(fd,n)
+def hook(event,args):
+ if event.startswith(("socket.","subprocess.","os.system","os.spawn","os.exec")):raise AssertionError("network/process")
+ if event in ("os.rename","os.remove","os.mkdir","os.rmdir","os.symlink","os.link","os.chmod","os.truncate","os.utime"):raise AssertionError("mutation")
+ if event=="open":
+  path,mode,flags=args
+  assert not flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND),"write open"
+  if not flags&os.O_DIRECTORY:assert str(path)=="PAGE.HTM","non-HTML open"
+  events.append("directory" if flags&os.O_DIRECTORY else "html")
+os.read=guarded_read;sys.addaudithook(hook)
+r=ac.Scan(ac.Limits()).run(sys.argv[2]);print(json.dumps({"report":r,"events":events}))
+'''.replace('\n+','\n')
        proc=subprocess.run([sys.executable,'-B','-c',code,str(TOOL),str(self.root)],capture_output=True,text=True,timeout=12)
        self.assertEqual(proc.returncode,0,proc.stderr);r=json.loads(proc.stdout)
        self.assertEqual(r['report']['exit_code'],0);self.assertEqual(r['report']['counts']['checked'],3)
        self.assertEqual(r['report']['counts']['excluded'],3);self.assertEqual(r['events'].count('html'),1)
        self.assertNotIn('SECRET',proc.stdout)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--tool',required=True)
    args,rest=parser.parse_known_args();TOOL=Path(args.tool).resolve()
    unittest.main(argv=[sys.argv[0]]+rest)

#!/usr/bin/env python3
"""Sequential synthetic Linux resource probes; no external dependencies."""
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def limits():
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (5, 5))


def run_case(directory, name, left, right, expected):
    paths = [directory / 'left.json', directory / 'right.json']
    for path, value in zip(paths, (left, right)):
        path.write_bytes(value)
    hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    command = [sys.executable, str(ROOT/'json_response_diff.py'), *map(str, paths), '--format', 'json']
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = time.monotonic()
        proc = subprocess.Popen(command, stdout=out, stderr=err, preexec_fn=limits)
        while True:
            pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
            if pid:
                proc.returncode = os.waitstatus_to_exitcode(status)
                break
            if time.monotonic()-start > 10:
                proc.kill()
                proc.wait()
                raise AssertionError(name + ': wall timeout')
            time.sleep(.02)
        elapsed = time.monotonic()-start
        out.seek(0); err.seek(0)
        report = json.loads(out.read())
        stderr = err.read().decode()
    unchanged = hashes == [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
    assert proc.returncode == expected, (name, proc.returncode, stderr)
    assert unchanged
    assert usage.ru_maxrss < 200 * 1024, (name, usage.ru_maxrss)
    return {'case':name, 'input_bytes':[len(left),len(right)], 'exit_code':proc.returncode,
            'status':report['status'], 'error_code':report.get('error',{}).get('code'),
            'wall_seconds':round(elapsed,4), 'cpu_seconds':round(usage.ru_utime+usage.ru_stime,4),
            'max_rss_kib':usage.ru_maxrss, 'input_sha256_unchanged':unchanged}


def main():
    with tempfile.TemporaryDirectory(prefix='json-diff-probe-') as tmp:
        directory=Path(tmp)
        exact=b'"'+b'a'*(4*1024*1024-2)+b'"'
        maximum_array=b'['+b','.join([b'0']*99_999)+b']'
        many_left=b'['+b','.join([b'0']*10_001)+b']'
        many_right=many_left.replace(b'0',b'1')
        expansion_left=json.dumps(['界'*350_000]*2,ensure_ascii=False).encode()
        expansion_right=json.dumps(['語'*350_000]*2,ensure_ascii=False).encode()
        prefix='x'*1_000_000
        prefix_left=json.dumps({prefix:{str(i):0 for i in range(1000)}}).encode()
        prefix_right=json.dumps({prefix:{str(i):1 for i in range(1000)}}).encode()
        nested_left=b'{\"'+b'~'*50_000+b'\":'
        nested_left=nested_left*64+b'0'+b'}'*64
        nested_right=nested_left[:-65]+b'1'+b'}'*64
        cases=[('byte_boundary_equal',exact,exact,0),
               ('token_boundary_equal',maximum_array,maximum_array,0),
               ('oversized_rejected',exact+b' ',b'{}',2),
               ('too_deep_rejected',b'['*65+b'0'+b']'*65,b'{}',2),
               ('too_many_differences',many_left,many_right,2),
               ('output_expansion_rejected',expansion_left,expansion_right,2),
               ('long_pointer_prefix_bounded',prefix_left,prefix_right,2),
               ('long_nested_pointer_bounded',nested_left,nested_right,1)]
        results=[run_case(directory,*case) for case in cases]
    print(json.dumps({'platform':sys.platform,'python':sys.version.split()[0],
                      'limits':{'address_space_mib':256,'cpu_seconds':5,'wall_seconds':10,'rss_assertion_mib':200},
                      'results':results},indent=2))


if __name__=='__main__':
    main()

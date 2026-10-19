# JSON Response Diff

[Türkçe kullanım](README.md)

An offline Python CLI for comparing **two local UTF-8 JSON files**, from left to right. The CLI and automated tests use only the Python standard library. No installation, account, API, network, telemetry, or input writes. Output goes to the terminal by default.

## Run

From the package directory:

```bash
python3 json_response_diff.py examples/before.json examples/after.json
python3 json_response_diff.py examples/before.json examples/after.json --format json
python3 json_response_diff.py examples/before.json examples/after.json --exclude /request_id
python3 json_response_diff.py examples/before.json examples/before.json
python3 json_response_diff.py --help
python3 -m unittest discover -s tests -v
```

The first two commands return 10 differences and exit `1`. Excluding `/request_id` leaves 9 differences. Comparing a file with itself returns `0`.

Tested on **CachyOS with Python 3.14.8** only. The source uses Python 3.10+ syntax; other Python versions and operating systems have not been tested.

## Meaning of a difference

`left` is the baseline; `right` is the candidate. `added` means present only on the right; `removed` means present only on the left; `changed` means the type or value differs.

Object key order does not matter. Object traversal uses Unicode code point order; array traversal uses increasing numeric indexes. Arrays are order sensitive; this is positional comparison, without an element alignment algorithm.

Missing is different from `null`. Boolean `false` differs from number `0`, and `true` differs from `1`. Integer tokens such as `1` differ from decimal/exponent tokens such as `1.0` or `1e0`. Within each number category, exact `Decimal` values are compared without binary float rounding: `1.0`, `1.00`, and `1e0` are equal; `-0` equals `0` and `-0.0` equals `0.0`. There is no tolerance.

Strings are compared exactly without Unicode normalization. Valid surrogate pairs are accepted; unpaired surrogates are rejected.

An entirely added, removed, or type-changed object/array is one difference at that pointer. Its report value is a type-and-size summary; its descendants are not enumerated again. This is a structural report, not a patch, input reconstruction, or a full raw-value dump.

## Exact JSON Pointer exclusions

The root pointer is the empty string `""`; `/` addresses the empty object key. `/items/0` addresses the first array element. Escape `~` as `~0` and `/` as `~1`: the key path `meta["a/b"]["~key"]` becomes `/meta/a~1b/~0key`. URI fragments such as `#/id` and percent decoding are not supported.

```bash
python3 json_response_diff.py examples/before.json examples/after.json \
  --exclude /request_id --exclude /meta/a~1b/~0key
```

There are **no default exclusions**, including `owner`, `tenant`, `id`, or `request_id`. `/id` does not exclude `/nested/id` or `/id2`. `/*` is a literal pointer to a key named `*`, not a wildcard. An unmatched exclusion has no effect. Array indexes must match exactly: `/items/01` does not equal `/items/1`.

Excluding a pointer skips its value, including descendants when that value is a container. Excluding `/a/x` does not hide the removal of the entire `/a` object, whose difference is at `/a`. Explicit `--exclude ''` skips the entire root value and may produce equality. The report always lists the chosen exclusions. Exclusions are comparison controls, not a redaction feature. Both documents are validated before exclusions are applied; exclusions cannot hide invalid input.

## Exit codes and output

| Code | Meaning |
| --- | --- |
| `0` | Valid inputs are equal under the selected exclusions |
| `1` | Valid inputs differ |
| `2` | Usage, input, output, or incomplete-comparison error |

Text results go to stdout; text errors go to stderr. `--format json` emits one JSON result or error document to stdout. On error, `status` is `"error"`, `complete` is `false`, and `error` is present; partial differences are not returned. `--help` and `--version` return plain text and exit `0`. Unknown options are rejected. There is no `--output` feature. An output delivery failure returns `2`; a closed pipe may prevent delivery of any error report.

Successful machine reports contain `schema_version: 1`, `direction: "left_to_right"`, `status`, `complete`, sorted `excluded`, a `summary`, and ordered `differences`. A real scalar example:

```json
{
  "kind": "changed",
  "path": "/count",
  "before": {"type": "integer", "value": "1"},
  "after": {"type": "decimal", "value": "1.0"}
}
```

Number `value` fields are **strings** to preserve precision in downstream JSON readers. Strings, booleans, and null use their native JSON types. Containers use summaries such as `{"type":"object","size":3}`. A missing side omits its `before` or `after` field, rather than representing absence as null. Reports use ASCII escapes, including for terminal control characters. Output is deterministic for the same values, numeric spellings, exclusions, and format.

## Fixed limits and strict validation

| Resource | Maximum |
| --- | --- |
| Each input file | 4 MiB = 4,194,304 bytes |
| Object/array nesting | 64 containers; a scalar root has depth 0 |
| Lexical tokens per input | 100,000, including keys, scalar values, and container openings |
| Reported differences | 10,000 |
| Report | 8 MiB UTF-8, including JSON escape expansion |
| Number token | 128 characters; exponent magnitude up to 10,000 |
| Exclusions | 100 options, each pointer up to 1,024 UTF-8 bytes |

There are no flags to raise these limits. Depth and lexical tokens are scanned before allocating the parsed tree. The byte limit is checked both against file metadata and by bounded reading. Duplicate keys (including escaped equivalents), `NaN`, `Infinity`, `-Infinity`, malformed UTF-8/JSON, UTF-8 BOM, unpaired surrogates, unreadable inputs, and non-regular inputs such as FIFOs, directories, and devices are rejected. Symlinks to regular files are accepted.

These limits are not a universal OS-level memory or runtime guarantee. The CLI does not impose RAM or CPU quotas itself. On Linux, `tests/resource_probe.py` constrains each synthetic child to 256 MiB of address space, 5 CPU seconds and 10 wall seconds.

## Tests

```bash
python3 -m unittest discover -s tests -v
# Optional Linux resource checks:
python3 tests/resource_probe.py
```

On 2026-10-19, all 35 automated tests passed on CachyOS with Python 3.14.8, with no failures or skips. Eight synthetic resource probes also passed. Synthetic input hashes remained unchanged. No success is claimed for other operating systems or Python versions. No CI workflow is included; the commands above can be run manually.

## License

[MIT](LICENSE) — Copyright (c) 2026 Muhammet0-1.

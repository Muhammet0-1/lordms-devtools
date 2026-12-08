# AssetCase

**A small offline Python CLI for supported local static asset path checks.**
[Türkçe](README.md) · Version 1.0.0 · Pre-publication review package

An HTML document may request `logo.png` while the deployed file is `Logo.png`. AssetCase compares `img src`, `script src` and stylesheet `link href` references with real directory entries. It distinguishes missing files, case candidates and ambiguous candidates. It never renames or repairs anything and is not a security scanner or a guarantee that a site works.

## Run

No third-party dependencies. Tested on Linux x86_64 / Python 3.14.9. Windows, macOS and other Python versions were not tested. Required POSIX fd/no-follow APIs must exist; otherwise the scanner returns `platform_unsupported` and exit 2. Windows support is not claimed.

```console
python3 -B assetcase.py ./dist
python3 -B assetcase.py ./dist --format json
python3 -B assetcase.py examples/demo
python3 -B assetcase.py examples/fixed --format json
python3 -B -m unittest discover -s tests -v
```

The program prints to stdout. It performs no network requests, shell calls or file writes. Only regular `.html`/`.htm` files inside the selected root are read, using strict UTF-8 with optional BOM. Extensions are recognized without regard to case. Asset bodies are not opened; only names/stat metadata are checked. A file named `.html` is still read as a discovered HTML document even if another document references it as an asset.

## Resolution contract

Relative references start in the HTML document's directory. `/assets/a.png` starts at the supplied static output root, not the operating-system root. Choose the complete output root, not an individual page or arbitrary subfolder. Hosting under a URL subpath requires a separate build base-path review.

Query and fragment values are removed before matching and never reported. Percent decoding runs once with strict UTF-8. A literal `+` remains a plus. Internal spaces and `%20` work. Asset dot segments normalize only within the selected root; escape attempts fail visibly. A trailing slash, /. or /.. retains directory meaning and never exactly matches a regular file. Input-root components are opened and validated before dot removal, so a missing/file/symlink component cannot be hidden by a later .. segment. Malformed percent sequences, encoded `/`, backslash, `?` or `#`, controls/bidi characters, leading/trailing whitespace, backslashes and drive/colon paths are unsupported. The tool does not guess browser/server-specific interpretations.

Every component first seeks an exact directory entry. If none exists, Unicode `casefold()` produces candidates only. One is `case_mismatch`; multiple are `ambiguous`. Exact entries win even when other case variants exist. Parent directory case differences are included. Ambiguity stops at that component, showing up to eight candidate prefixes and the total `candidate_count`. No path is silently equated or changed. NFC-only candidates are `unicode_candidate`, an incomplete result (2); Unicode normalization is never silently applied.

## Output and exit codes

| Code | Status | Meaning |
| --- | --- | --- |
| 0 | `supported_checks_no_findings` | No findings in supported local path checks. This can include zero checked references; inspect the counts. |
| 1 | `path_findings` | At least one `missing`, `case_mismatch`, `ambiguous` or `not_file` result. |
| 2 | `incomplete` | Invalid, unreadable, unsupported, limited or incomplete input. **2 takes priority over 1** while retaining any findings. |

`counts.references_total = counts.checked + counts.excluded`. Checked includes supported lookups with findings. Document/filesystem issues do not add references. Exclusions are counted by reason. JSON has `schema_version: 1`, stable key order, sorted directory/HTML traversal and no timestamp or absolute input root. An unchanged stable snapshot produces byte-identical output. Argument syntax errors use argparse's stderr and exit 2 rather than the scan JSON schema. CTRL-C uses normal Python cancellation behavior.

Paths are prefixed `$ROOT/`. Text and JSON use ASCII escapes for terminal safety. No raw HTML, query values or OS exception details appear. Filenames can still contain sensitive information; review reports before sharing.

## Incomplete checks and scope

Remote, protocol-relative, data, other-scheme and fragment-only references are counted as not checked. They do not alone force exit 2. Empty/missing image sources and query-only references are incomplete. Inline scripts without src are not references. Non-stylesheet links and page hyperlinks are outside the counted set.

Any `base` element makes all local references in that document incomplete, including root-relative paths (conservatively also target-only base). `img`/`source srcset`, visible inline CSS `url()`/`@import`, template/SVG/MathML contexts, duplicate attributes, buffered incomplete markup and invalid numeric character references are visible incomplete issues. HTMLParser is not a validator: not every malformed HTML form is detected, and browser DOM behavior is not reproduced.

Read the `limitations` included in every report. CSS file contents, CSS URLs/imports, dynamic JavaScript, framework routing and server rewrites are not evaluated. An exact stylesheet path says nothing about its background images. MIME, decoding, HTTP/CORS/CSP, rendering and site security are separate checks. Exit 0 does not cover those areas.

No symlink is followed, including root ancestors. Symlinks and special entries anywhere in the tree are skipped with exit 2. Directory descriptors anchor opens; HTML reads require no-follow and regular-file checks, with stat checks before/after reading. Assets get metadata checks only. Use a stable, trusted local snapshot. This is not a sandbox against hostile concurrent rename/mount operations.

Fixed CLI limits: 1,000 HTML files; 2 MiB each; 32 MiB total HTML reads; 20,000 references/parser-event budget; 50,000 directory entries; depth 64; 1,024 path characters; 255 UTF-8 bytes per name; 20,000 detailed issues plus a limit marker. Enumeration is bounded before sorting. Limits are not automatically raised. Incomplete/limited output must never be treated as a clean scan.

## Synthetic examples and testing

`examples/demo` has four local references: wrong-case `assets/logo.png` (actual `assets/Logo.png`), missing `assets/hero.png`, exact CSS and exact script. Expected checked=4, excluded=0, exit 1. The adjacent expected JSON is generated by the CLI. `examples/fixed` is a separate corrected fixture: four exact paths and exit 0. The scanner does not change either fixture. These are synthetic, not a customer-site assessment.

Review the source reference and build output, make a deliberate correction, regenerate the output and rerun the tool. Then retest in a browser. The acceptance suite includes path resolution, case/ambiguity, Unicode, exclusions, invalid input, symlinks, limits, deterministic JSON/exits and unchanged input hashes. A child-process audit hook rejects scanner network/process/write operations and non-HTML content opens. Linux evidence does not establish behavior on untested systems.

## Alternatives and license

[htmltest](https://github.com/wjdp/htmltest) covers broader generated-HTML checks. [Lychee's local-folder recipe](https://lychee.cli.rs/recipes/local-folder/) documents local root checking and URL remapping. Neither was installed or benchmarked in this task; no uniqueness or superiority claim is made.

Proposed license: [MIT](LICENSE), copyright 2026 Muhammet Sarıdoğan. The distribution contains code/tests and synthetic fixtures written for this task, no copied third-party implementation, bundled dependency, font or customer data. Final ownership/license/publication approval remains with the user. [Official MIT text](https://opensource.org/license/mit).

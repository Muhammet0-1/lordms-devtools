# LordMS DevTools

[![CI](https://github.com/Muhammet0-1/lordms-devtools/actions/workflows/ci.yml/badge.svg)](https://github.com/Muhammet0-1/lordms-devtools/actions/workflows/ci.yml)

[Türkçe](README.md)

Small, offline, read-only checks to run before a release, deployment or backup sign-off. Each tool answers one question, makes no network requests, never modifies your files, and uses only the Python standard library or plain JavaScript.

These tools used to live in separate repositories. They were merged here with their commit history preserved; the old repositories are archived and point here.

## Tools

| Tool | Question it answers | Language |
| --- | --- | --- |
| [AssetCase](tools/assetcase) | Do local asset paths in static HTML output exist on disk, with matching letter case? | Python |
| [BackupCompare](tools/backupcompare) | Are the files in a backup folder really identical to the source (SHA-256)? | Python |
| [ComposeVolumeCheck](tools/composevolumecheck) | After a Compose redeploy, does a service point at a different volume name? | Python |
| [CookieDelta](tools/cookiedelta) | How did the attributes of two redacted `Set-Cookie` headers change? | JavaScript (browser) |
| [EnvContract](tools/envcontract) | Which keys are missing or extra between two dotenv files? Values are never printed. | Python |
| [JSON Response Diff](tools/json-response-diff) | Which fields changed between two JSON responses? | Python |
| [RedirectMapCheck](tools/redirectmapcheck) | Does a CSV redirect plan contain conflicts, duplicates, cycles or chains? | Python |
| [ZipScope](tools/zipscope) | Does the final ZIP's file inventory match an approved allowlist? | Python |

## Usage

Each tool's README covers setup, examples and limits. The general pattern:

```sh
git clone https://github.com/Muhammet0-1/lordms-devtools
cd lordms-devtools/tools/envcontract
python3 envcontract.py examples/reference.env examples/target.env
```

Python tools use 3.10+ syntax; the verified environment is Linux x86_64 with CPython 3.14. Windows and macOS were not tested.

## Tests

GitHub Actions runs every tool's suite separately on each push ([ci.yml](.github/workflows/ci.yml)).

## Limits

These tools produce review signals, not security scans, repairs or guarantees. A "same" result does not prove data health; a "different" result does not prove data loss.

## License

Each tool is MIT-licensed via the `LICENSE` file in its folder.

Scoped and verified by Muhammet Sarıdoğan (LordMS), developed with AI assistance. Articles and guides: [lordms.net](https://lordms.net)

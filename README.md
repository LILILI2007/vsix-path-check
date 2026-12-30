# VSIX Path Check

Catch files lost between your working tree and a packaged VS Code extension.
For example, with vsce 4.1.1 we could package a JavaScript snippet extension
even when `.vscodeignore` excluded its declared `./demo.json`.
Run this check on the same VSIX you plan to publish.

## Install and run

Download the source ZIP from [Releases](https://github.com/LILILI2007/vsix-path-check/releases),
unzip and open a terminal in its root. Python 3.9+ with the standard library is
enough. You can copy just `vsix_path_check.py` into your project.

```sh
python vsix_path_check.py "my extension.vsix"
python vsix_path_check.py "my extension.vsix" --json
python vsix_path_check.py "my extension.vsix" --show-paths
```

Use `python3` or `py -3` if needed. For example, in an extension project with
vsce already installed, gate your publish step on this command succeeding:

```sh
vsce package -o candidate.vsix && python vsix_path_check.py candidate.vsix --json
```

Example of exit 1:

```json
{"checked": 1, "findings": [{"field": "contributes.snippets[0].path", "reason": "missing"}]}
```

Check the first snippet declaration against the build output, package.json
files list and .vscodeignore. Restore the file or correct its spelling,
rebuild and rerun. Paths are omitted unless you pass `--show-paths`.

- **0** means no findings, possibly zero supported references. Check the count.
- **1** means a missing, empty, invalid or nonportable reference, case mismatch,
  ambiguous match (including case-fold collisions), or unsupported entry
  such as a symbolic link or encrypted file.
- **2** means a usage or input error. For input errors JSON contains an `error` string.

## Scope

Reads `extension/package.json` from the ZIP and checks these
[contribution points](https://code.visualstudio.com/api/references/contribution-points)
relative to the extension root:

- grammars, snippets, themes, iconThemes and productIconThemes paths
- languages configuration and icons, commands icons, and viewsContainers
  icons in activitybar, panel and secondarySidebar (including light/dark pairs)
- jsonValidation URLs beginning with `./`

Skips theme icon strings like `$(rocket)`. Use forward slashes.
Absolute paths, parent segments, repeated separators and colons are flagged
even if a particular host could resolve them. Matching uses ZIP spelling and
Python case folding. These are portability checks, not a host emulator.

No extraction, network requests or extension execution. The manifest must be
unique UTF-8 JSON (optional BOM, unique keys), stored or deflated, up to 4 MiB.
Only ZIP metadata is checked for referenced assets. This does not validate
their contents, nested theme resources, runtime lookups, main/browser entry
points, signatures or the full VSIX schema. Use resource limits for untrusted
inputs since ZIP directories and JSON take memory. Smoke-test in an isolated
VS Code profile before release.

## Development

Run `python -m unittest -v` from this directory. Tests build temporary archives
and need no external tools. MIT licensed.

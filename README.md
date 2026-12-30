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

## Check runtime files

An extension can package successfully and then fail on activation because
a dependency is missing. See [Prisma language-tools #533](https://github.com/prisma/language-tools/issues/533).
For an extension that loads an external module at runtime, check the exact
files you expect to ship.

~~~sh
python vsix_path_check.py candidate.vsix --require-file main.js --require-file node_modules/local-runtime/index.js --json
~~~

Supply paths relative to extension/ without that prefix. Use forward
slashes and no parent segments. Each occurrence checks one nonempty
regular file. Findings use zero-based argument positions such as
required[1]. Add --show-paths to include filenames.

With vsce 4.1.1 our unbundled fixture passed the command above after
normal packaging. Packaging it with --no-dependencies omitted the
module and gave exit 1. For bundled extensions, check the bundle and
any external files it still needs. This option does not resolve imports,
infer dependencies or test activation.

## Check Unix launch permissions

An installed helper can exist and still fail to launch with EACCES
([SQF.VSC #1](https://github.com/ffredyk/SQF.VSC/issues/1)).
For programs launched directly on Linux or macOS, repeat this option
for each extension-relative path.

~~~sh
python vsix_path_check.py candidate.vsix --require-executable bin/tool --show-paths --json
~~~

This includes the runtime file checks above. A file without the Unix
owner execute bit gives exit 1 and missing-owner-execute under
executable[0] for the first argument. Missing mode metadata also fails.
[VS Code's ZIP reader](https://github.com/microsoft/vscode/blob/main/src/vs/base/node/zip.ts)
reads the upper 16 bits of the external attributes and falls back to
0644 when they are zero.

In a Windows test, vsce 4.1.1 packed a shell script with mode 0666.
On a Unix build host, run chmod u+x bin/tool before packaging, then
recheck the final VSIX. Use --require-file for scripts passed explicitly
to an interpreter. This check only reads ZIP metadata. Test installation
and launch on the target OS to catch architecture, interpreter, mount
or installation permission issues.

## Check a release against the intended extension and version

Pass the identity expected by the release job, independently of the file
you downloaded. For example, to catch a stale candidate under the same
filename, use the version from the release tag without its leading v.

~~~sh
python vsix_path_check.py candidate.vsix --expect-release example.demo@1.2.3 --expect-target linux-x64 --json
~~~

The release check compares publisher, name and version in the packaged
extension/package.json and Publisher, Id and Version in the XML Identity.
This adds six exact, case-sensitive comparisons. Missing or different
values give exit 1 and a release-mismatch finding for each affected field.
For example, package.json.version and Identity.Version both failed when
we supplied a 1.2.2 build in place of 1.2.3. Values are omitted from
these diagnostics. Rebuild from the intended checkout and check again.

Use letters (ASCII), digits, underscores or hyphens in each identifier.
Start the version with a digit. Letters, digits, dots, plus signs and
hyphens can follow. This compares literal labels without validating
semantic versions, signatures or the origin of the package. The same
XML requirements as the platform check below apply.

## Verify the selected release artifact

When a release job downloads or renames a VSIX, check its embedded target
before installation. A universal package can ship a helper that fails on
the intended platform ([sqlite-viewer #98](https://github.com/qwtel/sqlite-viewer-vscode/issues/98)).

~~~sh
python vsix_path_check.py candidate.vsix --expect-target linux-x64 --json
~~~

This adds one check and reports the declared target in the JSON target
field. A different value gives target-mismatch and exit 1. Matching is
exact. Use universal for a VSIX built without a target. Use web for a
web target. This checks the label only. Verify the bundled machine code
and smoke-test the extension separately.

This option requires a unique extension.vsixmanifest in the ZIP root,
using the VSIX 2011 namespace and a single Metadata/Identity element.
An absent TargetPlatform attribute means universal. The XML must be
UTF-8, stored or deflated, at most 4 MiB and free of DOCTYPE declarations.
Missing or unsupported metadata gives exit 2.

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
By default only ZIP metadata is checked for referenced assets. This does not validate
their contents, nested theme resources, runtime lookups, main/browser entry
points, signatures or the full VSIX schema. Use resource limits for untrusted
inputs since ZIP directories and JSON take memory. Smoke-test in an isolated
VS Code profile before release.

## Check nested icons and fonts

```sh
python vsix_path_check.py candidate.vsix --theme-assets --json
```

Use this when a theme JSON ships but its SVG, PNG or font files may have
been filtered out. Follows each distinct file or product icon theme once,
checking every iconDefinitions entry for iconPath and iconMaskPath, and every fonts
src path. Paths resolve from the theme directory. For example,
`dist/theme.json` can reference `../icons/git.svg` inside the extension.
Attempts to climb above the root are flagged. Empty image and mask
strings are ignored as placeholders. Both paths are checked when present,
even if the current rendering mode uses only one.

A field ending in `-> iconDefinitions[0].iconPath` points to the first
definition in JSON order (zero based). Use --show-paths locally to see
the declared path. The count includes nested references, even for unused
definitions. Only packaged files are visible, so generated-at-runtime
assets can produce findings. The same JSON limits apply to each theme,
with a combined 16 MiB theme budget. JSON comments and trailing commas
are unsupported and give exit 2. The default check skips theme contents.

## Development

Run `python -m unittest -v` from this directory. Tests build temporary archives
and need no external tools. MIT licensed.
